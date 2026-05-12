import tempfile
import threading
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.exception import BizException
from app.modules.ai.image_ocr_service import ImageOCRService
from app.modules.ai.service import AIService
from app.modules.document.service import DocumentService
from app.modules.feishu.batch_generate_cards import BatchGenerateProofCardFactory
from app.modules.feishu.client import FeishuClient
from app.modules.feishu.session.entity import FeishuSession
from app.modules.feishu.session.repository import FeishuSessionRepository
from app.modules.proof_application.repository import ProofApplicationRepository
from app.modules.proof_batch.repository import ProofBatchRepository
from app.modules.proof_batch.service import ProofBatchService
from app.modules.proof_template.service import ProofTemplateService
from app.modules.proof_type.repository import ProofTypeRepository


class BatchGenerateProofSkill:
    SKILL_NAME = "batch_generate_proof"
    STATUS_ACTIVE = "ACTIVE"

    def __init__(
        self,
        db: Session,
        proof_type_repository: ProofTypeRepository,
        proof_template_service: ProofTemplateService,
    ):
        self.db = db
        self.proof_type_repository = proof_type_repository
        self.proof_template_service = proof_template_service
        self.session_repository = FeishuSessionRepository(db)
        self.client = FeishuClient()
        self.image_ocr_service = ImageOCRService()
        self.batch_service = ProofBatchService(
            db,
            ProofBatchRepository(db),
            ProofApplicationRepository(db),
            proof_type_repository,
            proof_template_service.repository,
            AIService(),
            DocumentService(),
        )

    def handle_existing_session(self, open_id: str, chat_id: str, content: str) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None
        normalized = (content or "").strip()
        if normalized in {"退出", "取消", "结束", "关闭"}:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": "已取消本次批量生成。"}
        batch_id = self._batch_id(session)
        if not batch_id:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": "当前批量生成会话已失效，请重新发起。"}
        recognized = self._apply_input_text(session, normalized)
        if recognized:
            self.send_excel_async_for_session(session.id, chat_id)
        return self._build_session_card(session)

    def handle_file_upload(self, open_id: str, chat_id: str, file_key: str, file_name: str, message_id: str | None = None) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None
        if Path(file_name or "").suffix.lower() != ".xlsx":
            return {"reply_type": "text", "content": "批量生成当前只接收修正后的 .xlsx 文件。"}
        batch_id = self._batch_id(session)
        if not batch_id:
            return {"reply_type": "text", "content": "当前批量生成会话已失效，请重新发起。"}
        target_path = Path(tempfile.gettempdir()) / f"proofdesk_batch_{batch_id}_{Path(file_name).name}"
        self.client.download_file(file_key, str(target_path), message_id=message_id)
        self.batch_service.import_excel(batch_id, target_path)
        return self._build_session_card(session)

    def handle_image_message(self, open_id: str, chat_id: str, image_key: str, message_id: str | None = None) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None
        if not image_key or not message_id:
            return {"reply_type": "text", "content": "图片消息缺少必要信息，无法识别。"}
        image_bytes, content_type = self.client.get_image_content(image_key, message_id)
        image_bytes, content_type = self._prepare_batch_ocr_image(image_bytes, content_type)
        text = self.image_ocr_service.extract_text(image_bytes, content_type)
        if not text:
            return {"reply_type": "text", "content": "图片里暂时没有识别到文字，可以直接发送自然语言描述。"}
        recognized = self._apply_input_text(session, text, source_type="image")
        if recognized:
            self.send_excel_async_for_session(session.id, chat_id)
        return self._build_session_card(session)

    def handle_post_message(self, open_id: str, chat_id: str, text: str, image_keys: list[str], message_id: str | None = None) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None
        parts = [text.strip()] if text and text.strip() else []
        for image_key in image_keys:
            if not image_key or not message_id:
                continue
            image_bytes, content_type = self.client.get_image_content(image_key, message_id)
            image_bytes, content_type = self._prepare_batch_ocr_image(image_bytes, content_type)
            image_text = self.image_ocr_service.extract_text(image_bytes, content_type)
            if image_text:
                parts.append(image_text)
        merged = "\n".join(parts).strip()
        if not merged:
            return {"reply_type": "text", "content": "这条图文消息里暂时没有识别到可处理的文字，可以把需求和图片再发一次。"}
        recognized = self._apply_input_text(session, merged, source_type="image")
        if recognized:
            self.send_excel_async_for_session(session.id, chat_id)
        return self._build_session_card(session)

    def start_from_message(self, open_id: str, chat_id: str, content: str = "") -> dict:
        self.session_repository.clear_active(open_id, chat_id)
        batch = self.batch_service.create_draft(open_id)
        session = self._create_session(open_id, chat_id, batch.id)
        if content:
            recognized = self._apply_input_text(session, content)
            if recognized:
                self.send_excel_async_for_session(session.id, chat_id)
        return self._build_session_card(session)

    def start_from_capability_click(self, open_id: str, chat_id: str) -> dict:
        return self.start_from_message(open_id, chat_id, "")

    def choose_proof_type(self, session_id: int, proof_type_id: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        self.batch_service.set_proof_type(self._batch_id(session), proof_type_id)
        return self._build_session_card(session), "success"

    def choose_template(self, session_id: int, template_id: int) -> tuple[dict, str, bool]:
        session = self._get_session(session_id)
        batch = self.batch_service.set_template(self._batch_id(session), template_id)
        context = self.session_repository.load_context(session)
        pending_text = context.pop("pending_text", "")
        context["preview_page_index"] = 0
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        recognized = False
        if pending_text:
            recognized = self._apply_input_text(session, pending_text)
        return self._build_session_card(session), "success", recognized

    def preview_page(self, session_id: int, page_index: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        context = self.session_repository.load_context(session)
        context["preview_page_index"] = max(0, int(page_index))
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return self._build_session_card(session, preview_mode="full"), "success"

    def confirm(self, session_id: int) -> tuple[dict, str, int]:
        session = self._get_session(session_id)
        batch = self.batch_service.confirm_generate(self._batch_id(session))
        self.session_repository.finish(session)
        detail = self.batch_service.get(batch.id)
        return {"reply_type": "card", "content": BatchGenerateProofCardFactory.progress_card(detail, detail.items)}, "success", batch.id

    def cancel(self, session_id: int) -> tuple[dict, str]:
        session = self._get_session(session_id)
        self.session_repository.finish(session)
        return {"reply_type": "card", "content": BatchGenerateProofCardFactory.processed_card("", status="cancelled")}, "warning"

    def get_excel_path(self, session_id: int) -> Path:
        session = self._get_session(session_id)
        return self.batch_service.export_excel(self._batch_id(session))

    def get_result_path(self, session_id: int) -> Path:
        session = self._get_session(session_id)
        detail = self.batch_service.get(self._batch_id(session))
        if not detail.result_zip_path or not Path(detail.result_zip_path).exists():
            raise BizException("批量结果文件尚未生成", error_code="BATCH_RESULT_NOT_READY")
        return Path(detail.result_zip_path)

    def run_generation_async(self, batch_id: int) -> None:
        threading.Thread(target=_run_generation, args=(batch_id,), daemon=True).start()

    def _prepare_batch_ocr_image(self, image_bytes: bytes, content_type: str) -> tuple[bytes, str]:
        try:
            with Image.open(BytesIO(image_bytes)) as image:
                width, height = image.size
                if height >= 180:
                    return image_bytes, content_type
                scale = min(3, max(2, int(180 / max(height, 1)) + 1))
                resized = image.convert("RGB").resize((width * scale, height * scale), Image.Resampling.LANCZOS)
                output = BytesIO()
                resized.save(output, format="PNG")
                return output.getvalue(), "image/png"
        except Exception:
            return image_bytes, content_type

    def send_excel_async_for_session(self, session_id: int, chat_id: str) -> None:
        if not chat_id:
            return
        try:
            excel_path = self.get_excel_path(session_id)
        except Exception:
            return
        threading.Thread(target=self._send_file, args=(chat_id, str(excel_path)), daemon=True).start()

    def _send_file(self, chat_id: str, file_path: str) -> None:
        try:
            upload = self.client.upload_file(file_path)
            file_key = upload.get("file_key")
            if file_key:
                self.client.reply_file(chat_id, file_key)
        except Exception:
            pass

    def _apply_input_text(self, session: FeishuSession, text: str, source_type: str = "text") -> bool:
        batch = self.batch_service.get(self._batch_id(session))
        if not text.strip():
            return False
        if not batch.template_id:
            selected_template_id = self._select_template_from_text(text)
            if not selected_template_id:
                self._save_pending_text(session, text)
                return False
            batch = self.batch_service.set_template(batch.id, selected_template_id)
            self._clear_pending_text(session)
        batch = self.batch_service.parse_text(batch.id, text, source_type=source_type)
        return batch.total_count > 0

    def _select_template_from_text(self, text: str) -> int | None:
        catalog = self._build_template_catalog()
        if not catalog:
            return None
        result = self._call_template_selector(text, catalog)
        if not isinstance(result, dict):
            return None
        template_id = self._parse_int(result.get("template_id"))
        if template_id and self._is_enabled_template_id(template_id):
            return template_id
        proof_type_name = str(result.get("proof_type_name") or "").strip()
        template_name = str(result.get("template_name") or "").strip()
        if not proof_type_name or not template_name:
            return None
        proof_type = self.proof_type_repository.get_by_name(proof_type_name)
        if not proof_type:
            return None
        template = self.proof_template_service.repository.get_by_name_and_type(template_name, proof_type.id)
        if template and template.status == "ENABLED":
            return template.id
        return None

    def _call_template_selector(self, text: str, catalog: list[dict[str, Any]]) -> dict | None:
        prompt = (
            "你是证明文件批量生成流程中的模板选择器。用户还没有手动选择模板。"
            "请根据用户提供的自然语言、图片 OCR 文本或图文合并文本，从系统模板目录中尽可能选择一个最匹配的模板。"
            "只能从给定目录中选择，不能编造证明类型或模板。"
            "如果能判断，请优先返回 template_id；如果实在无法判断，template_id 返回 null。"
            "只返回 JSON，格式为 "
            "{\"proof_type_name\":null,\"template_id\":null,\"template_name\":null,\"confidence\":0,\"reason\":\"\"}。"
            "选择依据：证明类型名称、模板名称、模板文件名、模板字段、模板正文摘要、用户文本中的关键词和字段。"
            "要求尽可能给出模板；只有完全缺少线索或多个模板无法区分时才返回 null。"
            f"系统模板目录: {catalog}\n"
            f"用户内容: {text}"
        )
        return self.batch_service.ai_service._call_json(prompt)

    def _build_template_catalog(self) -> list[dict[str, Any]]:
        catalog: list[dict[str, Any]] = []
        for proof_type in self.proof_type_repository.list_enabled():
            templates = []
            for template in self.proof_template_service.repository.list_by_proof_type(proof_type.id):
                template_path = Path(template.original_file_path)
                try:
                    template_text = self.proof_template_service.document_service.ai_template_text(template_path, max_length=800)
                except Exception:
                    template_text = ""
                templates.append(
                    {
                        "template_id": template.id,
                        "template_name": template.name,
                        "template_file_name": template_path.name,
                        "fields": self.proof_template_service.repository.get_fields(template.id),
                        "template_text": template_text,
                    }
                )
            if templates:
                catalog.append({"proof_type_name": proof_type.name, "templates": templates})
        return catalog

    def _is_enabled_template_id(self, template_id: int) -> bool:
        template = self.proof_template_service.repository.get_by_id(template_id)
        return bool(template and template.status == "ENABLED")

    def _save_pending_text(self, session: FeishuSession, text: str) -> None:
        context = self.session_repository.load_context(session)
        context["pending_text"] = text
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

    def _clear_pending_text(self, session: FeishuSession) -> None:
        context = self.session_repository.load_context(session)
        context.pop("pending_text", None)
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)

    def _build_session_card(self, session: FeishuSession, preview_mode: str = "cover") -> dict:
        context = self.session_repository.load_context(session)
        batch = self.batch_service.get(self._batch_id(session))
        proof_types = self._enabled_proof_types()
        selected_proof_type_id = batch.proof_type_id
        templates = self.proof_template_service.list_enabled_by_proof_type(selected_proof_type_id) if selected_proof_type_id else []
        template = self.proof_template_service.get(batch.template_id) if batch.template_id else None
        image_keys = []
        current_page = max(0, int(context.get("preview_page_index") or 0))
        if batch.template_id:
            image_keys = self._ensure_preview_keys(session, batch.template_id, current_page, preview_mode=preview_mode)
        ask_text = "发送截图/自然语言进行识别，或上传修正后的 xlsx。批量生成限定为当前所选模板。"
        return {
            "reply_type": "card",
            "content": BatchGenerateProofCardFactory.workbench_card(
                session_id=session.id,
                batch=batch,
                proof_types=proof_types,
                selected_proof_type_id=selected_proof_type_id,
                templates=templates,
                selected_template_id=batch.template_id,
                proof_type_name=self._proof_type_name(selected_proof_type_id),
                template_name=template.name if template else "",
                image_keys=image_keys,
                current_page=current_page,
                items=batch.items,
                ask_text=ask_text,
            ),
        }

    def _ensure_preview_keys(self, session: FeishuSession, template_id: int, page_index: int, preview_mode: str) -> list[str]:
        context = self.session_repository.load_context(session)
        image_cache = context.setdefault("image_key_cache", {})
        cache_key = str(template_id)
        cached = image_cache.get(cache_key) or {}
        preview_paths = self.proof_template_service.ensure_preview_images(template_id) if preview_mode == "full" else self.proof_template_service.ensure_cover_preview_image(template_id)
        if not preview_paths:
            return []
        preview_keys = cached.get("preview_keys") or [""] * len(preview_paths)
        if len(preview_keys) < len(preview_paths):
            preview_keys.extend([""] * (len(preview_paths) - len(preview_keys)))
        page_index = max(0, min(page_index, len(preview_paths) - 1))
        if not preview_keys[page_index] and Path(preview_paths[page_index]).exists():
            image_key = self.client.upload_image(preview_paths[page_index]).get("image_key", "")
            if image_key:
                preview_keys[page_index] = image_key
        cached["preview_keys"] = preview_keys
        image_cache[cache_key] = cached
        context["image_key_cache"] = image_cache
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return preview_keys if preview_keys[page_index] else []

    def _create_session(self, open_id: str, chat_id: str, batch_id: int) -> FeishuSession:
        return self.session_repository.save(
            FeishuSession(
                open_id=open_id,
                chat_id=chat_id,
                skill_name=self.SKILL_NAME,
                status=self.STATUS_ACTIVE,
                context_json=self.session_repository.dump_context({"batch_id": batch_id, "preview_page_index": 0, "image_key_cache": {}}),
            )
        )

    def _get_session(self, session_id: int) -> FeishuSession:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            raise BizException("当前批量生成卡片已失效，请重新发起。")
        return session

    def _batch_id(self, session: FeishuSession) -> int:
        return int(self.session_repository.load_context(session).get("batch_id") or 0)

    def _enabled_proof_types(self) -> list[dict]:
        return [{"id": item.id, "name": item.name} for item in self.proof_type_repository.list_enabled()]

    def _proof_type_name(self, proof_type_id: int | None) -> str:
        if not proof_type_id:
            return ""
        proof_type = self.proof_type_repository.get_by_id(proof_type_id)
        return proof_type.name if proof_type else ""

    @staticmethod
    def _parse_int(value) -> int | None:
        try:
            if value in (None, ""):
                return None
            return int(value)
        except (TypeError, ValueError):
            return None


def _run_generation(batch_id: int) -> None:
    db = SessionLocal()
    try:
        proof_type_repository = ProofTypeRepository(db)
        from app.modules.proof_template.repository import ProofTemplateRepository

        template_repository = ProofTemplateRepository(db)
        service = ProofBatchService(
            db,
            ProofBatchRepository(db),
            ProofApplicationRepository(db),
            proof_type_repository,
            template_repository,
            AIService(),
            DocumentService(),
        )
        service.run_generation(batch_id)
    except Exception:
        try:
            repository = ProofBatchRepository(db)
            batch = repository.get_batch(batch_id)
            if batch:
                batch.status = "FAILED"
                repository.save_batch(batch)
        except Exception:
            pass
        raise
    finally:
        db.close()
