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


class GenerateProofSkill:
    SKILL_NAME = "generate_proof"
    STATUS_ACTIVE = "ACTIVE"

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

    def handle_existing_session(self, open_id: str, chat_id: str, content: str) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None
        normalized = (content or "").strip()
        if normalized in {"退出", "取消", "结束", "关闭"}:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": "已退出本次生成证明流程。"}
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        if not application_id:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": "当前生成会话已失效，请重新发起。"}
        self.app_service.apply_message_fill(application_id, normalized)
        return self._build_session_card(session)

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
        if len(templates) == 1:
            application = self.app_service.set_template(application.id, templates[0].id)
        self._update_context_from_application(session, application)
        return self._build_session_card(session), "success"

    def choose_template(self, session_id: int, template_id: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        application_id = int(self.session_repository.load_context(session).get("application_id") or 0)
        application = self.app_service.set_template(application_id, template_id)
        self._update_context_from_application(session, application)
        return self._build_session_card(session), "success"

    def preview_page(self, session_id: int, page_index: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        context["preview_page_index"] = max(0, int(page_index))
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return self._build_session_card(session), "success"

    def save_form(self, session_id: int, form_value: dict) -> tuple[dict, str]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        field_values = self._extract_field_values(form_value)
        document_name = (form_value.get("document_name") or "").strip() or None
        application = self.app_service.update_fields(application_id, field_values, document_name=document_name)
        self._update_context_from_application(session, application)
        return self._build_session_card(session), "success"

    def confirm(self, session_id: int, form_value: dict) -> tuple[dict, str, int]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        field_values = self._extract_field_values(form_value)
        document_name = (form_value.get("document_name") or "").strip() or None
        application = self.app_service.update_fields(application_id, field_values, document_name=document_name)
        application_vo = self.app_service.confirm_generate(application.id, document_name=document_name)
        self.session_repository.finish(session)
        return (
            {
                "reply_type": "card",
                "content": GenerateProofCardFactory.processed_card(application_vo.application_no, application_vo.document_name or "", status="confirmed"),
            },
            "success",
            application_vo.id,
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
            return {"reply_type": "text", "content": "当前还没有启用中的证明类型，请先创建证明类型和模板。"}
        self.session_repository.clear_active(open_id, chat_id)
        application = self.app_service.ensure_draft(open_id)
        if initial_message:
            application = self.app_service.apply_message_fill(application.id, initial_message)
        session = self.session_repository.save(
            FeishuSession(
                open_id=open_id,
                chat_id=chat_id,
                skill_name=self.SKILL_NAME,
                status=self.STATUS_ACTIVE,
                context_json=self.session_repository.dump_context(
                    {
                        "application_id": application.id,
                        "preview_page_index": 0,
                        "image_key_cache": {},
                    }
                ),
            )
        )
        self._update_context_from_application(session, application)
        return self._build_session_card(session)

    def _build_session_card(self, session: FeishuSession) -> dict:
        context = self.session_repository.load_context(session)
        application_id = int(context.get("application_id") or 0)
        application = self.app_service.ensure_document_name(application_id)
        proof_types = self._enabled_proof_types()
        selected_proof_type_id = application.proof_type_id
        templates = self.proof_template_service.list_enabled_by_proof_type(selected_proof_type_id) if selected_proof_type_id else []
        template = self.proof_template_service.get(application.template_id) if application.template_id else None
        image_keys = self._ensure_preview_keys(session, application.template_id) if application.template_id else []
        current_page = 0
        if image_keys:
            current_page = max(0, min(int(context.get("preview_page_index") or 0), len(image_keys) - 1))
        current_data = json_loads(application.collected_data, {})
        missing_fields = json_loads(application.missing_fields, [])
        filled_fields = {key: value for key, value in current_data.items() if value not in (None, "")}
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
            document_name=application.document_name or "",
            filled_fields=filled_fields,
            missing_fields=missing_fields,
            ask_text=question,
            image_keys=image_keys,
            current_page=current_page,
        )
        return {"reply_type": "card", "content": card}

    def _ensure_preview_keys(self, session: FeishuSession, template_id: int | None) -> list[str]:
        if not template_id:
            return []
        context = self.session_repository.load_context(session)
        image_cache = context.setdefault("image_key_cache", {})
        cache_key = str(template_id)
        cached = image_cache.get(cache_key) or {}
        preview_keys = cached.get("preview_keys") or []
        if preview_keys:
            return [str(item) for item in preview_keys if item]
        preview_paths = self.proof_template_service.ensure_preview_images(template_id)
        preview_keys = []
        for path in preview_paths:
            if not Path(path).exists():
                continue
            image_key = self.feishu_client.upload_image(path).get("image_key", "")
            if image_key:
                preview_keys.append(image_key)
        cached["preview_keys"] = preview_keys
        image_cache[cache_key] = cached
        context["image_key_cache"] = image_cache
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return preview_keys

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

    def _extract_field_values(self, form_value: dict) -> dict:
        fields: dict[str, str] = {}
        for key, value in (form_value or {}).items():
            if not key.startswith("field__"):
                continue
            field_name = key.replace("field__", "", 1)
            fields[field_name] = value
        return fields

    def _get_session(self, session_id: int) -> FeishuSession:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            raise BizException("当前生成证明卡片已失效，请重新发起。")
        return session
