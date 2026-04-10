from sqlalchemy.orm import Session

from app.modules.ai.service import AIService
from app.modules.feishu.cards import FeishuCardFactory
from app.modules.feishu.session.entity import FeishuSession
from app.modules.feishu.session.repository import FeishuSessionRepository
from app.modules.proof_type.dto import ProofTypeCreateDTO
from app.modules.proof_type.service import ProofTypeService
from app.modules.skill_runtime.loader import RuntimeSkillLoader


class CreateProofTypeSkill:
    SKILL_NAME = "create-proof-type"
    EXIT_KEYWORDS = {"退出", "结束"}

    def __init__(self, db: Session, proof_type_service: ProofTypeService, ai_service: AIService):
        self.db = db
        self.proof_type_service = proof_type_service
        self.ai_service = ai_service
        self.session_repository = FeishuSessionRepository(db)
        self.runtime_skill = RuntimeSkillLoader().load(self.SKILL_NAME)

    @property
    def waiting_name_status(self) -> str:
        return self.runtime_skill.definition.states["waiting_name"]

    @property
    def waiting_confirm_status(self) -> str:
        return self.runtime_skill.definition.states["waiting_confirm"]

    def has_active_session(self, open_id: str, chat_id: str) -> bool:
        session = self.session_repository.get_active(open_id, chat_id)
        return bool(session and session.skill_name == self.SKILL_NAME)

    def handle_existing_session(self, open_id: str, chat_id: str, message: str) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None

        if (message or "").strip() in self.EXIT_KEYWORDS:
            self.session_repository.finish(session)
            return {
                "reply_type": "text",
                "content": "已退出创建证明类型流程。",
            }

        if session.status == self.waiting_name_status:
            context = self.session_repository.load_context(session)
            decision = self.ai_service.run_create_proof_type_skill(
                skill_markdown=self.runtime_skill.content,
                current_state="WAITING_NAME",
                user_message=message,
                context=context,
            )
            if decision.next_action == "show_confirm_card" and decision.proof_type_name:
                context["proof_type_name"] = decision.proof_type_name
                session.status = self.waiting_confirm_status
                if not session.open_id and open_id:
                    session.open_id = open_id
                session.context_json = self.session_repository.dump_context(context)
                self.session_repository.save(session)
                return {
                    "reply_type": "card",
                    "content": self._build_confirm_card(session.id, decision.proof_type_name),
                }
            return {
                "reply_type": "text",
                "content": decision.reply or self.runtime_skill.definition.messages.retry_ask_name,
            }

        return None

    def start_from_message(self, open_id: str, chat_id: str, message: str) -> dict:
        self.session_repository.clear_active(open_id, chat_id)
        decision = self.ai_service.run_create_proof_type_skill(
            skill_markdown=self.runtime_skill.content,
            current_state="INIT",
            user_message=message,
            context={},
        )
        if decision.next_action == "show_confirm_card" and decision.proof_type_name:
            session = FeishuSession(
                open_id=open_id,
                chat_id=chat_id,
                skill_name=self.SKILL_NAME,
                status=self.waiting_confirm_status,
                context_json=self.session_repository.dump_context({"proof_type_name": decision.proof_type_name}),
            )
            session = self.session_repository.save(session)
            return {
                "reply_type": "card",
                "content": self._build_confirm_card(session.id, decision.proof_type_name),
            }

        session = FeishuSession(
            open_id=open_id,
            chat_id=chat_id,
            skill_name=self.SKILL_NAME,
            status=self.waiting_name_status,
            context_json=self.session_repository.dump_context({}),
        )
        self.session_repository.save(session)
        return {
            "reply_type": "text",
            "content": decision.reply or self.runtime_skill.definition.messages.ask_name,
        }

    def start_from_capability_click(self, open_id: str, chat_id: str) -> dict:
        self.session_repository.clear_active(open_id, chat_id)
        session = FeishuSession(
            open_id=open_id,
            chat_id=chat_id,
            skill_name=self.SKILL_NAME,
            status=self.waiting_name_status,
            context_json=self.session_repository.dump_context({}),
        )
        self.session_repository.save(session)
        return {
            "reply_type": "text",
            "content": self.runtime_skill.definition.messages.ask_name,
        }

    def confirm(self, session_id: int, form_value: dict) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return (
                {"reply_type": "text", "content": self.runtime_skill.definition.messages.expired_message},
                "warning",
            )

        proof_type_name = (form_value.get("proof_type_name") or "").strip()
        if not proof_type_name:
            return (
                {"reply_type": "text", "content": self.runtime_skill.definition.messages.empty_name_message},
                "error",
            )

        proof_type = self.proof_type_service.create(
            ProofTypeCreateDTO(
                name=proof_type_name,
                status=self.runtime_skill.definition.actions.default_status,
            )
        )
        self.session_repository.finish(session)
        return (
            {
                "reply_type": "text",
                "content": self.runtime_skill.definition.messages.success_template.format(
                    name=proof_type.name,
                    code=proof_type.code,
                ),
            },
            "success",
        )

    def cancel(self, session_id: int) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前会话已结束。"}, "warning")
        self.session_repository.finish(session)
        return ({"reply_type": "text", "content": self.runtime_skill.definition.messages.cancel_message}, "warning")

    def _build_confirm_card(self, session_id: int, proof_type_name: str) -> dict:
        card = self.runtime_skill.definition.card
        actions = self.runtime_skill.definition.actions
        return FeishuCardFactory.confirm_create_proof_type_card(
            session_id=session_id,
            proof_type_name=proof_type_name,
            title=card.title,
            subtitle=card.subtitle,
            helper_text=self.runtime_skill.definition.messages.confirm_helper,
            input_label=card.input_label,
            input_placeholder=card.input_placeholder,
            confirm_text=card.confirm_text,
            cancel_text=card.cancel_text,
            confirm_action=actions.confirm_action,
            cancel_action=actions.cancel_action,
        )
