from pathlib import Path

from sqlalchemy.orm import Session

from app.core.exception import BizException
from app.core.json_utils import json_loads
from app.modules.feishu.client import FeishuClient
from app.modules.feishu.generate_cards import GenerateProofCardFactory
from app.modules.feishu.session.entity import FeishuSession
from app.modules.feishu.session.repository import FeishuSessionRepository
from app.modules.proof_application.service import ProofApplicationService
from app.modules.proof_template.service import ProofTemplateService
from app.modules.proof_type.repository import ProofTypeRepository
from app.modules.skill_runtime.loader import RuntimeSkillLoader


class GenerateProofSkill:
    SKILL_NAME = "generate_proof"
    RUNTIME_SKILL_NAME = "generate-proof"
    STATUS_ACTIVE = "ACTIVE"
    HIDDEN_CARD_FIELDS = {"issue_date", "language"}

    def __init__(
        self,
        db: Session,
        proof_type_repository: ProofTypeRepository,
        proof_template_service: ProofTemplateService,
        app_service: ProofApplicationService,
    ):
        self.db = db
        self.proof_type_repository = proof_type_repository
        self.proof_template_service = proof_template_service
        self.app_service = app_service
        self.session_repository = FeishuSessionRepository(db)
        self.feishu_client = FeishuClient()
        self.runtime_skill = RuntimeSkillLoader().load(self.RUNTIME_SKILL_NAME)

    def handle_existing_session(self, open_id: str, chat_id: str, content: str) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None
        normalized = (content or "").strip()
        if normalized in {"退出", "取消", "结束", "关闭"}:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": self.runtime_skill.definition.messages.cancel_message}
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        if not application_id:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": self.runtime_skill.definition.messages.expired_message}
        application = self.app_service.apply_message_fill(application_id, normalized)
        self.session_repository.finish(session)
        next_session = self._create_session(open_id, chat_id, application.id)
        self._update_context_from_application(next_session, application)
        return self._build_session_card(next_session, preview_mode="cover")

    def start_from_message(self, open_id: str, chat_id: str, content: str) -> dict:
        return self._start(open_id, chat_id, initial_message=content)

    def start_from_capability_click(self, open_id: str, chat_id: str) -> dict:
        return self._start(open_id, chat_id, initial_message="")

    def choose_proof_type(self, session_id: int, proof_type_id: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        application_id = int(self.session_repository.load_context(session).get("application_id") or 0)
        application = self.app_service.set_proof_type(application_id, proof_type_id)
        templates = self.proof_template_service.list_enabled_by_proof_type(proof_type_id)
        if not templates:
            raise BizException("当前证明类型下没有可用模板", error_code="NO_ENABLED_TEMPLATE")
        self._update_context_from_application(session, application)
        return self._build_session_card(session, preview_mode="cover"), "success"

    def choose_template(self, session_id: int, template_id: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        application_id = int(self.session_repository.load_context(session).get("application_id") or 0)
        application = self.app_service.set_template(application_id, template_id)
        self._update_context_from_application(session, application)
        return self._build_session_card(session, preview_mode="cover"), "success"

    def preview_page(self, session_id: int, page_index: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        context["preview_page_index"] = max(0, int(page_index))
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return self._build_session_card(session, preview_mode="full"), "success"

    def save_form(self, session_id: int, form_value: dict) -> tuple[dict, str]:
        session = self._get_session(session_id)
        return self._build_session_card(session, preview_mode="cover"), "success"

    def confirm(self, session_id: int, form_value: dict) -> tuple[dict, str, int]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        application = self.app_service.ensure_document_name(application_id)
        application_vo = self.app_service.confirm_generate(application.id)
        self.session_repository.finish(session)
        return (
            {
                "reply_type": "card",
                "content": GenerateProofCardFactory.processed_card(application_vo.application_no, application_vo.document_name or "", status="confirmed"),
            },
            "success",
            application_vo.id,
        )

    def prepare_confirm(self, session_id: int, form_value: dict) -> tuple[dict, str, int]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        application = self.app_service.ensure_document_name(application_id)
        missing_fields = json_loads(application.missing_fields, [])
        if missing_fields:
            raise BizException(f"字段未补齐，仍缺少: {', '.join(missing_fields)}", error_code="APPLICATION_FIELDS_MISSING")
        if not application.template_id:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        self.session_repository.finish(session)
        return (
            {
                "reply_type": "card",
                "content": GenerateProofCardFactory.processed_card(application.application_no, application.document_name or "", status="confirmed"),
            },
            "success",
            application.id,
        )

    def cancel(self, session_id: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        self.app_service.cancel(application_id)
        self.session_repository.finish(session)
        return (
            {
                "reply_type": "card",
                "content": GenerateProofCardFactory.processed_card("", "", status="cancelled"),
            },
            "warning",
        )

    def _start(self, open_id: str, chat_id: str, initial_message: str) -> dict:
        proof_types = self._enabled_proof_types()
        if not proof_types:
            return {"reply_type": "text", "content": self.runtime_skill.definition.messages.ask_name}
        self.session_repository.clear_active(open_id, chat_id)
        application = self.app_service.ensure_draft(open_id)
        if initial_message:
            application = self.app_service.apply_message_fill(application.id, initial_message)
        session = self._create_session(open_id, chat_id, application.id)
        self._update_context_from_application(session, application)
        return self._build_session_card(session, preview_mode="cover")

    def _create_session(self, open_id: str, chat_id: str, application_id: int) -> FeishuSession:
        return self.session_repository.save(
            FeishuSession(
                open_id=open_id,
                chat_id=chat_id,
                skill_name=self.SKILL_NAME,
                status=self.STATUS_ACTIVE,
                context_json=self.session_repository.dump_context(
                    {
                        "application_id": application_id,
                        "preview_page_index": 0,
                        "image_key_cache": {},
                    }
                ),
            )
        )

    def _build_session_card(self, session: FeishuSession, preview_mode: str = "cover") -> dict:
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        application = self.app_service.ensure_document_name(application_id)
        proof_types = self._enabled_proof_types()
        selected_proof_type_id = application.proof_type_id
        templates = self.proof_template_service.list_enabled_by_proof_type(selected_proof_type_id) if selected_proof_type_id else []
        template = self.proof_template_service.get(application.template_id) if application.template_id else None
        current_page = 0
        display_page_from_context = preview_mode == "full"
        image_keys = []
        if application.template_id:
            current_page = max(0, int(context.get("preview_page_index") or 0))
            if preview_mode == "full":
                image_keys = self._ensure_preview_keys(session, application.template_id, current_page)
            else:
                current_page = 0
                image_keys = self._ensure_cover_preview_keys(session, application.template_id)
        if image_keys:
            if not display_page_from_context:
                current_page = 0
            else:
                current_page = max(0, min(int(context.get("preview_page_index") or 0), len(image_keys) - 1))
        current_data = json_loads(application.collected_data, {})
        missing_fields = json_loads(application.missing_fields, [])
        template_fields = self.proof_template_service.repository.get_fields(application.template_id) if application.template_id else []
        visible_template_fields = [field for field in template_fields if field not in self.HIDDEN_CARD_FIELDS]
        field_entries = self._build_field_entries(visible_template_fields, current_data, missing_fields)
        question = self.app_service.ai_service.build_follow_up_question(missing_fields, current_data) if missing_fields else "信息已经齐全，确认后即可生成证明文件。"
        proof_type_name = ""
        if selected_proof_type_id:
            proof_type = self.proof_type_repository.get_by_id(selected_proof_type_id)
            proof_type_name = proof_type.name if proof_type else ""
        card = GenerateProofCardFactory.workbench_card(
            session_id=session.id,
            application_id=application.id,
            proof_types=proof_types,
            selected_proof_type_id=selected_proof_type_id,
            templates=templates,
            selected_template_id=application.template_id,
            proof_type_name=proof_type_name,
            template_name=template.name if template else "",
            application_no=application.application_no,
            document_name="",
            field_entries=field_entries,
            ask_text=question,
            image_keys=image_keys,
            current_page=current_page,
        )
        return {"reply_type": "card", "content": card}

    def _ensure_preview_keys(self, session: FeishuSession, template_id: int | None, page_index: int) -> list[str]:
        if not template_id:
            return []
        context = self.session_repository.load_context(session)
        image_cache = context.setdefault("image_key_cache", {})
        cache_key = str(template_id)
        cached = image_cache.get(cache_key) or {}
        preview_paths = self.proof_template_service.ensure_preview_images(template_id)
        if not preview_paths:
            return []
        page_index = max(0, min(int(page_index), len(preview_paths) - 1))
        preview_keys = cached.get("preview_keys") or [""] * len(preview_paths)
        if len(preview_keys) < len(preview_paths):
            preview_keys.extend([""] * (len(preview_paths) - len(preview_keys)))
        target_path = preview_paths[page_index]
        if not preview_keys[page_index] and Path(target_path).exists():
            image_key = self.feishu_client.upload_image(target_path).get("image_key", "")
            if image_key:
                preview_keys[page_index] = image_key
        cached["preview_keys"] = preview_keys
        image_cache[cache_key] = cached
        context["image_key_cache"] = image_cache
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return preview_keys if preview_keys[page_index] else []

    def _ensure_cover_preview_keys(self, session: FeishuSession, template_id: int | None) -> list[str]:
        if not template_id:
            return []
        context = self.session_repository.load_context(session)
        image_cache = context.setdefault("image_key_cache", {})
        cache_key = str(template_id)
        cached = image_cache.get(cache_key) or {}
        preview_paths = self.proof_template_service.get_preview_images(template_id)
        if not preview_paths:
            preview_paths = self.proof_template_service.ensure_cover_preview_image(template_id)
        if not preview_paths:
            return []
        preview_keys = cached.get("preview_keys") or [""] * len(preview_paths)
        if len(preview_keys) < len(preview_paths):
            preview_keys.extend([""] * (len(preview_paths) - len(preview_keys)))
        first_path = preview_paths[0]
        if not preview_keys[0] and Path(first_path).exists():
            image_key = self.feishu_client.upload_image(first_path).get("image_key", "")
            if image_key:
                preview_keys[0] = image_key
        cached["preview_keys"] = preview_keys
        image_cache[cache_key] = cached
        context["image_key_cache"] = image_cache
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return preview_keys if preview_keys[0] else []

    def _update_context_from_application(self, session: FeishuSession, application) -> None:
        context = self.session_repository.load_context(session)
        context["application_id"] = application.id
        if context.get("selected_template_id") != application.template_id:
            context["preview_page_index"] = 0
        context["selected_proof_type_id"] = application.proof_type_id
        context["selected_template_id"] = application.template_id
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

    def _enabled_proof_types(self) -> list[dict]:
        return [{"id": item.id, "name": item.name} for item in self.proof_type_repository.list_enabled()]

    def _build_field_entries(self, template_fields: list[str], current_data: dict, missing_fields: list[str]) -> list[dict]:
        field_entries: list[dict] = []
        missing_field_set = set(missing_fields)
        for field_name in template_fields:
            value = current_data.get(field_name)
            field_entries.append(
                {
                    "label": field_name,
                    "value": "" if value in (None, "") else str(value),
                    "is_missing": field_name in missing_field_set or value in (None, ""),
                }
            )
        return field_entries

    def _get_session(self, session_id: int) -> FeishuSession:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            raise BizException(self.runtime_skill.definition.messages.expired_message)
        return session
