from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exception import BizException
from app.modules.document.service import DocumentService
from app.modules.feishu.cards import FeishuCardFactory
from app.modules.feishu.client import FeishuClient
from app.modules.feishu.session.entity import FeishuSession
from app.modules.feishu.session.repository import FeishuSessionRepository
from app.modules.proof_template.dto import ProofTemplateCreateDTO
from app.modules.proof_template.service import ProofTemplateService
from app.modules.proof_type.repository import ProofTypeRepository


class CreateProofTemplateSkill:
    SKILL_NAME = "create-proof-template"
    WAITING_PROOF_TYPE = "WAITING_PROOF_TYPE"
    WAITING_FILE_UPLOAD = "WAITING_FILE_UPLOAD"
    WAITING_CONFIRM = "WAITING_CONFIRM"
    EXIT_KEYWORDS = {"退出", "结束"}

    def __init__(
        self,
        db: Session,
        proof_type_repository: ProofTypeRepository,
        proof_template_service: ProofTemplateService,
        document_service: DocumentService,
    ):
        self.proof_type_repository = proof_type_repository
        self.proof_template_service = proof_template_service
        self.document_service = document_service
        self.session_repository = FeishuSessionRepository(db)
        self.feishu_client = FeishuClient()

    def handle_existing_session(self, open_id: str, chat_id: str, message: str) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None

        if (message or "").strip() in self.EXIT_KEYWORDS:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": "已退出创建证明模板流程。"}

        if session.status == self.WAITING_FILE_UPLOAD:
            return {"reply_type": "text", "content": "请上传模板文件（支持 .doc / .docx）。"}

        if session.status == self.WAITING_CONFIRM:
            return {"reply_type": "text", "content": "请在上一张确认卡片上点击确认保存或取消。"}

        return None

    def start_from_message(self, open_id: str, chat_id: str) -> dict:
        proof_types = self._enabled_proof_types()
        if not proof_types:
            return {"reply_type": "text", "content": "当前没有可用证明类型，请先创建并启用证明类型。"}

        self.session_repository.clear_active(open_id, chat_id)
        session = FeishuSession(
            open_id=open_id,
            chat_id=chat_id,
            skill_name=self.SKILL_NAME,
            status=self.WAITING_PROOF_TYPE,
            context_json=self.session_repository.dump_context({}),
        )
        session = self.session_repository.save(session)
        return {
            "reply_type": "card",
            "content": FeishuCardFactory.select_proof_type_for_template_card(session.id, proof_types),
        }

    def start_from_capability_click(self, open_id: str, chat_id: str) -> dict:
        return self.start_from_message(open_id, chat_id)

    def choose_proof_type(self, session_id: int, proof_type_id: int) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前会话已失效，请重新发起创建模板。"}, "warning")

        proof_type = self.proof_type_repository.get_by_id(proof_type_id)
        if not proof_type:
            return ({"reply_type": "text", "content": "所选证明类型不存在，请重新选择。"}, "error")

        context = self.session_repository.load_context(session)
        context["proof_type_id"] = proof_type.id
        context["proof_type_name"] = proof_type.name
        session.status = self.WAITING_FILE_UPLOAD
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

        return (
            {"reply_type": "text", "content": f"已选择【{proof_type.name}】。请上传 Word 模板（.doc / .docx）。"},
            "success",
        )

    def handle_file_upload(self, open_id: str, chat_id: str, file_key: str, file_name: str, message_id: str | None = None) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status != self.WAITING_FILE_UPLOAD:
            return None

        if not file_name:
            detail = self.feishu_client.get_file_detail(file_key, message_id=message_id)
            file_name = detail.get("file_name", "")

        if Path(file_name).suffix.lower() not in {".doc", ".docx"}:
            return {"reply_type": "text", "content": "仅支持 .doc 或 .docx 文件，请重新上传。"}

        context = self.session_repository.load_context(session)
        proof_type_id = context.get("proof_type_id")
        proof_type_name = context.get("proof_type_name", "")
        if not proof_type_id:
            return {"reply_type": "text", "content": "会话上下文缺少证明类型，请重新发起创建模板。"}

        incoming_dir = settings.template_storage_path / "_incoming"
        incoming_dir.mkdir(parents=True, exist_ok=True)
        local_path = incoming_dir / f"{session.id}_{Path(file_name).name}"
        self.feishu_client.download_file(file_key, str(local_path), message_id=message_id)
        working_template_path = self.document_service.ensure_docx_template(
            local_path,
            incoming_dir / f"{session.id}_{Path(file_name).stem}.docx",
        )

        fields = self.document_service.scan_template_fields(working_template_path)
        preview = self.document_service.preview_template_text(working_template_path)
        default_template_name = Path(file_name).stem
        preview_image_key = ""
        preview_image_keys: list[str] = []
        try:
            preview_dir = settings.template_storage_path / "_preview"
            preview_paths = self.document_service.render_template_preview_images(
                local_path,
                preview_dir,
                str(session.id),
                title=default_template_name,
                fields=fields,
                fallback_template_path=working_template_path,
                max_pages=10,
            )
            for preview_path in preview_paths:
                image_key = self.feishu_client.upload_image(str(preview_path)).get("image_key", "")
                if image_key:
                    preview_image_keys.append(image_key)
            preview_image_key = preview_image_keys[0] if preview_image_keys else ""
        except Exception:
            preview_image_key = ""
            preview_image_keys = []

        context.update(
            {
                "proof_type_id": int(proof_type_id),
                "proof_type_name": proof_type_name,
                "uploaded_file_path": str(local_path),
                "uploaded_working_file_path": str(working_template_path),
                "uploaded_file_name": file_name,
                "detected_fields": fields,
                "preview_text": preview,
                "preview_image_key": preview_image_key,
                "preview_image_keys": preview_image_keys,
                "preview_page_index": 0,
                "default_template_name": default_template_name,
            }
        )
        session.status = self.WAITING_CONFIRM
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

        return {
            "reply_type": "card",
            "content": FeishuCardFactory.confirm_create_proof_template_card(
                session_id=session.id,
                proof_type_name=proof_type_name,
                default_template_name=default_template_name,
                fields=fields,
                preview_text=preview,
                preview_image_key=preview_image_key,
                preview_image_keys=preview_image_keys,
                current_preview_page=0,
                file_name=file_name,
            ),
        }

    def preview_page(self, session_id: int, page_index: int, form_value: dict | None = None) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status != self.WAITING_CONFIRM:
            return ({"reply_type": "text", "content": "当前模板确认卡片已失效，请重新发起创建模板。"}, "warning")

        context = self.session_repository.load_context(session)
        image_keys = context.get("preview_image_keys") or ([context.get("preview_image_key")] if context.get("preview_image_key") else [])
        if not image_keys:
            return ({"reply_type": "text", "content": "当前模板没有可翻页的预览图。"}, "warning")

        if form_value and form_value.get("template_name"):
            context["default_template_name"] = form_value.get("template_name")

        current_page = max(0, min(int(page_index), len(image_keys) - 1))
        context["preview_page_index"] = current_page
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

        return (
            {
                "reply_type": "card",
                "content": FeishuCardFactory.confirm_create_proof_template_card(
                    session_id=session.id,
                    proof_type_name=context.get("proof_type_name", ""),
                    default_template_name=context.get("default_template_name", ""),
                    fields=context.get("detected_fields", []),
                    preview_text=context.get("preview_text", ""),
                    preview_image_key=image_keys[current_page],
                    preview_image_keys=image_keys,
                    current_preview_page=current_page,
                    file_name=context.get("uploaded_file_name", ""),
                ),
            },
            "success",
        )

    def confirm(self, session_id: int, form_value: dict) -> tuple[dict, str, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前会话已失效，请重新发起创建模板。"}, "warning", "")

        context = self.session_repository.load_context(session)
        template_name = (form_value.get("template_name") or context.get("default_template_name") or "").strip()
        if not template_name:
            return ({"reply_type": "text", "content": "模板名称不能为空。"}, "error", "")

        source_path = context.get("uploaded_file_path")
        proof_type_id = context.get("proof_type_id")
        proof_type_name = context.get("proof_type_name", "")
        detected_fields = context.get("detected_fields", [])
        if not source_path or not proof_type_id:
            return ({"reply_type": "text", "content": "会话上下文不完整，请重新发起创建模板。"}, "error", "")

        try:
            template = self.proof_template_service.create_from_local_file(
                ProofTemplateCreateDTO(name=template_name, proof_type_id=int(proof_type_id), status="ENABLED"),
                Path(source_path),
                detected_fields=detected_fields,
            )
        except BizException as exc:
            return ({"reply_type": "text", "content": f"模板保存失败：{exc.message}"}, "error", template_name)

        self.session_repository.finish(session)
        return (
            {"reply_type": "text", "content": f"模板创建成功：{template.name}（{template.code}），已绑定【{proof_type_name}】。"},
            "success",
            template_name,
        )

    def cancel(self, session_id: int) -> tuple[dict, str, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前会话已结束。"}, "warning", "")
        context = self.session_repository.load_context(session)
        template_name = context.get("default_template_name", "")
        self.session_repository.finish(session)
        return ({"reply_type": "text", "content": "已取消本次模板创建。"}, "warning", template_name)

    def _enabled_proof_types(self) -> list[dict]:
        items = self.proof_type_repository.list_enabled()
        return [{"id": item.id, "name": item.name, "code": item.code} for item in items]
