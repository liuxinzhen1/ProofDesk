from pathlib import Path

from sqlalchemy.orm import Session

from app.core.exception import BizException
from app.modules.feishu.cards import FeishuCardFactory
from app.modules.feishu.client import FeishuClient
from app.modules.feishu.session.entity import FeishuSession
from app.modules.feishu.session.repository import FeishuSessionRepository
from app.modules.proof_template.dto import ProofTemplateVO
from app.modules.proof_template.service import ProofTemplateService
from app.modules.proof_type.repository import ProofTypeRepository


class QueryProofTemplateSkill:
    SKILL_NAME = "query_proof_template"
    STATUS_BROWSING = "BROWSING"
    STATUS_PREVIEW = "PREVIEW"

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
        self.feishu_client = FeishuClient()

    def handle_existing_session(self, open_id: str, chat_id: str, content: str) -> dict | None:
        session = self.session_repository.get_active(open_id, chat_id)
        if not session or session.skill_name != self.SKILL_NAME:
            return None
        normalized = (content or "").strip()
        if normalized in {"退出", "取消", "结束", "关闭"}:
            self.session_repository.finish(session)
            return {"reply_type": "text", "content": "已退出查询证明模板流程。"}
        return None

    def start_from_message(self, open_id: str, chat_id: str) -> dict:
        return self._start(open_id, chat_id)

    def start_from_capability_click(self, open_id: str, chat_id: str) -> dict:
        return self._start(open_id, chat_id)

    def choose_proof_type(self, session_id: int, proof_type_id: int) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前查询卡片已失效，请重新进入查询证明模板。"}, "warning")
        context = self.session_repository.load_context(session)
        context["selected_proof_type_id"] = proof_type_id
        context["selected_template_id"] = None
        context["preview_page_index"] = 0
        session.status = self.STATUS_BROWSING
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return ({"reply_type": "card", "content": self._build_browser_card(session, context)}, "success")

    def open_template_preview(self, session_id: int, template_id: int) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前查询卡片已失效，请重新进入查询证明模板。"}, "warning")
        context = self.session_repository.load_context(session)
        context["selected_template_id"] = template_id
        context["preview_page_index"] = 0
        session.status = self.STATUS_PREVIEW
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return ({"reply_type": "card", "content": self._build_preview_card(session, context)}, "success")

    def preview_template_page(self, session_id: int, page_index: int) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前查询卡片已失效，请重新进入查询证明模板。"}, "warning")
        context = self.session_repository.load_context(session)
        context["preview_page_index"] = max(0, int(page_index))
        session.status = self.STATUS_PREVIEW
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return ({"reply_type": "card", "content": self._build_preview_card(session, context)}, "success")

    def back_to_template_list(self, session_id: int) -> tuple[dict, str]:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            return ({"reply_type": "text", "content": "当前查询卡片已失效，请重新进入查询证明模板。"}, "warning")
        context = self.session_repository.load_context(session)
        context["selected_template_id"] = None
        context["preview_page_index"] = 0
        session.status = self.STATUS_BROWSING
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return ({"reply_type": "card", "content": self._build_browser_card(session, context)}, "success")

    def get_download_path(self, session_id: int, template_id: int | None = None) -> Path:
        session = self.session_repository.get_by_id(session_id)
        if not session or session.skill_name != self.SKILL_NAME or session.status == "DONE":
            raise BizException("当前查询卡片已失效，请重新进入查询证明模板。")
        context = self.session_repository.load_context(session)
        resolved_template_id = template_id or context.get("selected_template_id")
        if not resolved_template_id:
            raise BizException("未选择模板，请先打开模板详情。")
        return self.proof_template_service.get_processed_file_path(int(resolved_template_id))

    def _start(self, open_id: str, chat_id: str) -> dict:
        proof_types = self._enabled_proof_types()
        if not proof_types:
            return {"reply_type": "text", "content": "当前还没有启用中的证明类型，请先创建证明类型和模板。"}
        self.session_repository.clear_active(open_id, chat_id)
        selected_proof_type_id = proof_types[0]["id"]
        session = self.session_repository.save(
            FeishuSession(
                open_id=open_id,
                chat_id=chat_id,
                skill_name=self.SKILL_NAME,
                status=self.STATUS_BROWSING,
                context_json=self.session_repository.dump_context(
                    {
                        "selected_proof_type_id": selected_proof_type_id,
                        "selected_template_id": None,
                        "preview_page_index": 0,
                        "image_key_cache": {},
                    }
                ),
            )
        )
        return {"reply_type": "card", "content": self._build_browser_card(session, self.session_repository.load_context(session))}

    def _build_browser_card(self, session: FeishuSession, context: dict) -> dict:
        proof_types = self._enabled_proof_types()
        selected_proof_type_id = int(context.get("selected_proof_type_id") or proof_types[0]["id"])
        templates = self.proof_template_service.list_enabled_by_proof_type(selected_proof_type_id)
        thumbnail_keys = self._ensure_template_thumbnail_keys(session, templates)
        return FeishuCardFactory.query_proof_template_browser_card(
            session_id=session.id,
            proof_types=proof_types,
            selected_proof_type_id=selected_proof_type_id,
            templates=templates,
            thumbnail_keys=thumbnail_keys,
        )

    def _build_preview_card(self, session: FeishuSession, context: dict) -> dict:
        template_id = context.get("selected_template_id")
        if not template_id:
            return self._build_browser_card(session, context)
        template = self.proof_template_service.get(int(template_id))
        image_keys = self._ensure_template_preview_keys(session, template)
        current_page = max(0, min(int(context.get("preview_page_index") or 0), len(image_keys) - 1)) if image_keys else 0
        context["preview_page_index"] = current_page
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return FeishuCardFactory.query_proof_template_preview_card(
            session_id=session.id,
            template=template,
            image_keys=image_keys,
            current_page=current_page,
        )

    def _ensure_template_thumbnail_keys(self, session: FeishuSession, templates: list[ProofTemplateVO]) -> dict[int, str]:
        mapping: dict[int, str] = {}
        context = self.session_repository.load_context(session)
        image_cache = context.setdefault("image_key_cache", {})
        for template in templates:
            cache_key = str(template.id)
            cached = image_cache.get(cache_key) or {}
            thumbnail_key = cached.get("thumbnail")
            if thumbnail_key:
                mapping[template.id] = thumbnail_key
                continue
            preview_paths = self.proof_template_service.ensure_preview_images(template.id)
            if not preview_paths:
                continue
            thumbnail_key = self.feishu_client.upload_image(preview_paths[0]).get("image_key", "")
            if not thumbnail_key:
                continue
            cached["thumbnail"] = thumbnail_key
            image_cache[cache_key] = cached
            mapping[template.id] = thumbnail_key
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return mapping

    def _ensure_template_preview_keys(self, session: FeishuSession, template: ProofTemplateVO) -> list[str]:
        context = self.session_repository.load_context(session)
        image_cache = context.setdefault("image_key_cache", {})
        cache_key = str(template.id)
        cached = image_cache.get(cache_key) or {}
        preview_keys = cached.get("preview_keys") or []
        if preview_keys:
            return [str(item) for item in preview_keys if item]

        preview_paths = self.proof_template_service.ensure_preview_images(template.id)
        preview_keys = []
        for path in preview_paths:
            image_key = self.feishu_client.upload_image(path).get("image_key", "")
            if image_key:
                preview_keys.append(image_key)
        cached["preview_keys"] = preview_keys
        if preview_keys and not cached.get("thumbnail"):
            cached["thumbnail"] = preview_keys[0]
        image_cache[cache_key] = cached
        session.context_json = self.session_repository.dump_context(context)
        self.session_repository.save(session)
        return preview_keys

    def _enabled_proof_types(self) -> list[dict]:
        return [{"id": item.id, "name": item.name} for item in self.proof_type_repository.list_enabled()]
