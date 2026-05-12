import json
import logging
from pathlib import Path
import threading
import time
from typing import Any

from lark_oapi.event.callback.model.p2_card_action_trigger import P2CardActionTriggerResponse
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.exception import BizException
from app.modules.ai.image_ocr_service import ImageOCRService
from app.modules.ai.service import AIService
from app.modules.document.service import DocumentService
from app.modules.feishu.admin_service import FeishuAdminService
from app.modules.feishu.batch_generate_cards import BatchGenerateProofCardFactory
from app.modules.feishu.batch_generate_proof_skill import BatchGenerateProofSkill
from app.modules.feishu.capability_service import FeishuCapabilityService
from app.modules.feishu.cards import FeishuCardFactory
from app.modules.feishu.client import FeishuClient
from app.modules.feishu.create_proof_template_skill import CreateProofTemplateSkill
from app.modules.feishu.create_proof_type_skill import CreateProofTypeSkill
from app.modules.feishu.generate_proof_skill import GenerateProofSkill
from app.modules.feishu.intent_service import FeishuIntentService
from app.modules.feishu.query_proof_template_skill import QueryProofTemplateSkill
from app.modules.proof_application.repository import ProofApplicationRepository
from app.modules.proof_application.service import ProofApplicationService
from app.modules.proof_template.repository import ProofTemplateRepository
from app.modules.proof_template.service import ProofTemplateService
from app.modules.proof_type.repository import ProofTypeRepository
from app.modules.proof_type.service import ProofTypeService

logger = logging.getLogger("proofdesk.feishu")
if not logger.handlers:
    log_path = Path("feishu-runtime.log").resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


class FeishuService:
    def __init__(self, db: Session):
        proof_type_repository = ProofTypeRepository(db)
        template_repository = ProofTemplateRepository(db)
        proof_type_service = ProofTypeService(proof_type_repository)
        document_service = DocumentService()
        proof_template_service = ProofTemplateService(template_repository, proof_type_repository, document_service)
        ai_service = AIService()
        self.app_service = ProofApplicationService(
            ProofApplicationRepository(db),
            proof_type_repository,
            template_repository,
            ai_service,
            document_service,
        )
        self.proof_type_repository = proof_type_repository
        self.template_repository = template_repository
        self.proof_type_service = proof_type_service
        self.proof_template_service = proof_template_service
        self.document_service = document_service
        self.ai_service = ai_service
        self.image_ocr_service = ImageOCRService()
        self.admin_service = FeishuAdminService(proof_type_service)
        self.intent_service = FeishuIntentService()
        self.capability_service = FeishuCapabilityService()
        self.create_proof_type_skill = CreateProofTypeSkill(db, proof_type_service, ai_service)
        self.create_proof_template_skill = CreateProofTemplateSkill(db, proof_type_repository, proof_template_service, document_service, ai_service)
        self.query_proof_template_skill = QueryProofTemplateSkill(db, proof_type_repository, proof_template_service)
        self.generate_proof_skill = GenerateProofSkill(db, proof_type_repository, proof_template_service, self.app_service)
        self.batch_generate_proof_skill = BatchGenerateProofSkill(db, proof_type_repository, proof_template_service)
        self.client = FeishuClient()

    def handle_message(self, open_id: str, chat_id: str, content: str, reply_message_id: str | None = None) -> dict:
        logger.info("receive message open_id=%s chat_id=%s content=%s", open_id, chat_id, content)

        skill_result = self.create_proof_type_skill.handle_existing_session(open_id, chat_id, content)
        if skill_result:
            self._dispatch_reply(chat_id, skill_result, reply_message_id=reply_message_id)
            return skill_result

        template_skill_result = self.create_proof_template_skill.handle_existing_session(open_id, chat_id, content)
        if template_skill_result:
            self._dispatch_reply(chat_id, template_skill_result, reply_message_id=reply_message_id)
            return template_skill_result

        query_skill_result = self.query_proof_template_skill.handle_existing_session(open_id, chat_id, content)
        if query_skill_result:
            self._dispatch_reply(chat_id, query_skill_result, reply_message_id=reply_message_id)
            return query_skill_result

        generate_skill_result = self.generate_proof_skill.handle_existing_session(open_id, chat_id, content)
        if generate_skill_result:
            self._dispatch_reply(chat_id, generate_skill_result, reply_message_id=reply_message_id)
            return generate_skill_result

        batch_generate_result = self.batch_generate_proof_skill.handle_existing_session(open_id, chat_id, content)
        if batch_generate_result:
            self._dispatch_reply(chat_id, batch_generate_result, reply_message_id=reply_message_id)
            return batch_generate_result

        admin_result = self.admin_service.try_handle(content)
        if admin_result:
            self._dispatch_reply(chat_id, admin_result, reply_message_id=reply_message_id)
            return admin_result

        capability_intent = self.intent_service.detect_capability(content)
        logger.info("keyword capability intent=%s confidence=%s content=%s", capability_intent.capability, capability_intent.confidence, content)
        if capability_intent.capability == "unknown":
            ai_capability = self.ai_service.detect_capability(content)
            logger.info("ai capability result=%s content=%s", ai_capability, content)
            capability_intent.capability = str(ai_capability.get("capability") or "unknown")
            capability_intent.confidence = str(ai_capability.get("confidence") or "low")
        logger.info("capability intent=%s confidence=%s", capability_intent.capability, capability_intent.confidence)

        if capability_intent.capability == "unknown":
            result = {
                "reply_type": "card",
                "content": FeishuCardFactory.capability_chooser_card(),
            }
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
            return result

        route_result = self.capability_service.route(capability_intent.capability, content)

        if route_result["action"] == "delegate_create_proof_type":
            result = self.create_proof_type_skill.start_from_message(open_id, chat_id, content)
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
            return result

        if route_result["action"] == "delegate_create_proof_template":
            result = self.create_proof_template_skill.start_from_message(open_id, chat_id)
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
            return result

        if route_result["action"] == "delegate_query_proof_template":
            result = self.query_proof_template_skill.start_from_message(open_id, chat_id)
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
            return result

        if route_result["action"] == "delegate_generate_proof":
            if not self.proof_type_repository.list_enabled():
                result = {
                    "reply_type": "text",
                    "content": "当前还没有任何证明类型。请先创建证明类型后再生成证明。",
                }
                self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
                return result
            result = self.generate_proof_skill.start_from_message(open_id, chat_id, content)
            logger.info("conversation result reply_type=%s", result.get("reply_type"))
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
            return result

        if route_result["action"] == "delegate_batch_generate_proof":
            result = self.batch_generate_proof_skill.start_from_message(open_id, chat_id, content)
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
            return result

        result = route_result["result"]
        if result.get("content") is None:
            result["content"] = FeishuCardFactory.capability_chooser_card()
        self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
        return result

    def handle_file_message(self, open_id: str, chat_id: str, file_key: str, file_name: str, reply_message_id: str | None = None) -> dict:
        logger.info("receive file open_id=%s chat_id=%s file_name=%s file_key=%s", open_id, chat_id, file_name, file_key)
        batch_result = self.batch_generate_proof_skill.handle_file_upload(
            open_id,
            chat_id,
            file_key,
            file_name,
            message_id=reply_message_id,
        )
        if batch_result:
            self._dispatch_reply(chat_id, batch_result, reply_message_id=reply_message_id)
            return batch_result

        result = self.create_proof_template_skill.handle_file_upload(
            open_id,
            chat_id,
            file_key,
            file_name,
            message_id=reply_message_id,
        )
        if result:
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)
            return result

        fallback = {"reply_type": "text", "content": "当前没有等待上传模板的会话，请先点击“创建证明模板”。"}
        self._dispatch_reply(chat_id, fallback, reply_message_id=reply_message_id)
        return fallback

    def handle_image_message(self, open_id: str, chat_id: str, image_key: str, reply_message_id: str | None = None) -> dict:
        logger.info("receive image open_id=%s chat_id=%s image_key=%s", open_id, chat_id, image_key)
        batch_result = self.batch_generate_proof_skill.handle_image_message(open_id, chat_id, image_key, message_id=reply_message_id)
        if batch_result:
            self._dispatch_reply(chat_id, batch_result, reply_message_id=reply_message_id)
            return batch_result

        if not image_key or not reply_message_id:
            fallback = {"reply_type": "text", "content": "当前图片消息缺少必要信息，暂时无法识别。"}
            self._dispatch_reply(chat_id, fallback, reply_message_id=reply_message_id)
            return fallback

        image_bytes, content_type = self.client.get_image_content(image_key, reply_message_id)
        extracted_text = self.image_ocr_service.extract_text(image_bytes, content_type)
        if not extracted_text:
            fallback = {"reply_type": "text", "content": "图片里的文字暂时没有识别出来，你也可以直接发文字给我。"}
            self._dispatch_reply(chat_id, fallback, reply_message_id=reply_message_id)
            return fallback

        logger.info("image ocr extracted_text=%s", extracted_text)
        return self.handle_message(open_id, chat_id, extracted_text, reply_message_id=reply_message_id)

    def handle_post_message(self, open_id: str, chat_id: str, raw_content: str | None, reply_message_id: str | None = None) -> dict:
        post_info = self.parse_message_post(raw_content)
        text = post_info.get("text", "")
        image_keys = post_info.get("image_keys", [])
        logger.info("receive post open_id=%s chat_id=%s text_len=%s image_count=%s", open_id, chat_id, len(text), len(image_keys))

        batch_result = self.batch_generate_proof_skill.handle_post_message(open_id, chat_id, text, image_keys, message_id=reply_message_id)
        if batch_result:
            self._dispatch_reply(chat_id, batch_result, reply_message_id=reply_message_id)
            return batch_result

        parts = []
        if text:
            parts.append(text)

        for image_key in image_keys:
            if not image_key or not reply_message_id:
                continue
            try:
                image_bytes, content_type = self.client.get_image_content(image_key, reply_message_id)
                extracted_text = self.image_ocr_service.extract_text(image_bytes, content_type)
            except Exception as exc:
                logger.exception("post image ocr failed image_key=%s err=%s", image_key, exc)
                continue
            if extracted_text:
                logger.info("post image ocr extracted_text=%s", extracted_text)
                parts.append(extracted_text)

        merged_content = "\n".join(part for part in parts if part).strip()
        if not merged_content:
            fallback = {"reply_type": "text", "content": "这条图文消息里暂时没有识别到可处理的文字，可以把需求和图片再发一次。"}
            self._dispatch_reply(chat_id, fallback, reply_message_id=reply_message_id)
            return fallback

        return self.handle_message(open_id, chat_id, merged_content, reply_message_id=reply_message_id)

    def handle_event(self, _: dict) -> dict:
        return {"message": "message events are handled by Feishu long connection in this deployment"}

    def handle_card_action(self, payload: dict) -> dict:
        action_payload = payload.get("action", {})
        return self._handle_action(
            action=action_payload.get("value", {}).get("action"),
            application_id=self._parse_int_id(action_payload.get("value", {}).get("application_id")),
            session_id=self._parse_int_id(action_payload.get("value", {}).get("session_id")),
            open_id=self._extract_open_id(payload),
            chat_id=self._extract_chat_id(payload),
            reply_message_id=self._extract_reply_message_id(payload),
            card_token=self._extract_card_token(payload),
            option_value=action_payload.get("option"),
            action_value=action_payload.get("value", {}),
            form_value=payload.get("form_value", {}),
        )

    def handle_long_connection_card_action(self, data: Any) -> P2CardActionTriggerResponse:
        event = getattr(data, "event", None)
        if event is None:
            logger.warning("card action event empty")
            return P2CardActionTriggerResponse({"toast": {"type": "error", "content": "鍗＄墖浜嬩欢涓虹┖"}})
        action = getattr(event, "action", None)
        context = getattr(event, "context", None)
        operator = getattr(event, "operator", None)
        operator_id = getattr(operator, "operator_id", None)
        value = getattr(action, "value", {}) or {}
        logger.info("receive card action action=%s application_id=%s session_id=%s", value.get("action"), value.get("application_id"), value.get("session_id"))
        raw_form_value = getattr(action, "form_value", {}) or {}
        # Some card variants submit single input via input_value instead of form_value.
        if not raw_form_value:
            input_value = getattr(action, "input_value", None)
            input_name = getattr(action, "name", None)
            if input_value and input_name:
                raw_form_value = {input_name: input_value}

        result = self._handle_action(
            action=value.get("action"),
            application_id=self._parse_int_id(value.get("application_id")),
            session_id=self._parse_int_id(value.get("session_id")),
            open_id=getattr(operator_id, "open_id", "") if operator_id else "",
            chat_id=getattr(context, "open_chat_id", "") if context else "",
            reply_message_id=getattr(context, "open_message_id", "") if context else "",
            card_token=getattr(event, "token", "") or getattr(action, "token", "") or getattr(context, "token", ""),
            option_value=getattr(action, "option", None),
            action_value=value,
            form_value=raw_form_value,
        )
        return P2CardActionTriggerResponse(result or {})

    def _handle_action(
        self,
        action: str | None,
        application_id: int | None,
        session_id: int | None,
        open_id: str,
        chat_id: str,
        reply_message_id: str,
        card_token: str,
        option_value: Any,
        action_value: dict,
        form_value: dict,
    ) -> dict:
        logger.info("handle action=%s application_id=%s session_id=%s chat_id=%s", action, application_id, session_id, chat_id)
        if action == "choose_capability":
            capability = action_value.get("capability")
            if capability == "create_proof_type":
                result = self.create_proof_type_skill.start_from_capability_click(open_id, chat_id)
                self._dispatch_reply_async(chat_id, result, reply_message_id=reply_message_id or None)
            elif capability == "create_proof_template":
                result = self.create_proof_template_skill.start_from_capability_click(open_id, chat_id)
                self._dispatch_reply_async(chat_id, result, reply_message_id=reply_message_id or None)
            elif capability == "query_proof_template":
                self._run_reply_builder_async(
                    chat_id,
                    lambda: self.query_proof_template_skill.start_from_capability_click(open_id, chat_id),
                    reply_message_id=reply_message_id or None,
                )
                return {"toast": {"type": "success", "content": "正在加载模板目录"}}
            elif capability == "generate_proof":
                result = self.generate_proof_skill.start_from_capability_click(open_id, chat_id)
                if result.get("reply_type") == "card":
                    return {"toast": {"type": "success", "content": "已进入生成证明流程"}, "card": {"type": "raw", "data": result["content"]}}
                self._dispatch_reply_async(chat_id, result, reply_message_id=reply_message_id or None)
            elif capability == "batch_generate_proof":
                result = self.batch_generate_proof_skill.start_from_capability_click(open_id, chat_id)
                if result.get("reply_type") == "card":
                    return {"toast": {"type": "success", "content": "已进入批量生成证明流程"}, "card": {"type": "raw", "data": result["content"]}}
                self._dispatch_reply_async(chat_id, result, reply_message_id=reply_message_id or None)
            else:
                result = self._build_capability_reply(capability)
                self._dispatch_reply_async(chat_id, result, reply_message_id=reply_message_id or None)
            return {"toast": {"type": "success", "content": "已切换到对应能力"}}

        if action == "choose_template_proof_type":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            selected = self._parse_int_id(self._parse_option_value(option_value))
            if selected is None:
                return {"toast": {"type": "warning", "content": "请选择证明类型"}}
            result, toast_type = self.create_proof_template_skill.choose_proof_type(session_id, selected)
            self._dispatch_reply_async(chat_id, result)
            return {"toast": {"type": toast_type, "content": result.get("content", "")}}

        if action == "template_preview_page":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            page_index = self._parse_int_id(action_value.get("page_index"))
            if page_index is None:
                return {"toast": {"type": "warning", "content": "预览页码无效"}}
            result, toast_type = self.create_proof_template_skill.preview_page(session_id, page_index, form_value)
            if result.get("reply_type") != "card":
                return {"toast": {"type": toast_type, "content": result.get("content", "处理完成")}}
            return {
                "toast": {"type": toast_type, "content": "已切换预览页"},
                "card": {"type": "raw", "data": result["content"]},
            }

        if action == "download_processed_template":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            try:
                template_path = self.create_proof_template_skill.get_processed_template_path(session_id)
                threading.Thread(
                    target=self._send_processed_template_file,
                    args=(chat_id, str(template_path)),
                    daemon=True,
                ).start()
                return {"toast": {"type": "success", "content": "正在发送处理后模板文件"}}
            except BizException as exc:
                return {"toast": {"type": "error", "content": exc.message}}

        if action == "query_template_choose_type":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            selected = self._parse_int_id(self._parse_option_value(option_value))
            if selected is None:
                return {"toast": {"type": "warning", "content": "请选择证明类型"}}
            result, toast_type = self.query_proof_template_skill.choose_proof_type(session_id, selected)
            if result.get("reply_type") != "card":
                return {"toast": {"type": toast_type, "content": result.get("content", "处理完成")}}
            return {
                "toast": {"type": toast_type, "content": "已切换证明类型"},
                "card": {"type": "raw", "data": result["content"]},
            }

        if action == "query_template_open_preview":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            template_id = self._parse_int_id(action_value.get("template_id"))
            if template_id is None:
                return {"toast": {"type": "warning", "content": "模板标识无效"}}
            builder = lambda: self.query_proof_template_skill.open_template_preview(session_id, template_id)[0]
            if reply_message_id:
                self._run_delayed_card_update(reply_message_id, builder)
            else:
                self._run_reply_builder_async(chat_id, builder, reply_message_id=None)
            return {"toast": {"type": "success", "content": "正在打开模板预览"}}

        if action == "query_template_preview_page":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            page_index = self._parse_int_id(action_value.get("page_index"))
            if page_index is None:
                return {"toast": {"type": "warning", "content": "预览页码无效"}}
            builder = lambda: self.query_proof_template_skill.preview_template_page(session_id, page_index)[0]
            if reply_message_id:
                self._run_delayed_card_update(reply_message_id, builder)
            else:
                self._run_reply_builder_async(chat_id, builder, reply_message_id=None)
            return {"toast": {"type": "success", "content": "正在切换预览页"}}

        if action == "query_template_back_to_list":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            builder = lambda: self.query_proof_template_skill.back_to_template_list(session_id)[0]
            if reply_message_id:
                self._run_delayed_card_update(reply_message_id, builder)
            else:
                self._run_reply_builder_async(chat_id, builder, reply_message_id=None)
            return {"toast": {"type": "success", "content": "正在返回模板列表"}}

        if action == "query_template_download":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            template_id = self._parse_int_id(action_value.get("template_id"))
            try:
                template_path = self.query_proof_template_skill.get_download_path(session_id, template_id)
                threading.Thread(
                    target=self._send_processed_template_file,
                    args=(chat_id, str(template_path)),
                    daemon=True,
                ).start()
                return {"toast": {"type": "success", "content": "正在发送模板文件"}}
            except BizException as exc:
                return {"toast": {"type": "error", "content": exc.message}}

        if action == "confirm_create_proof_template":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            result, toast_type, template_name = self.create_proof_template_skill.confirm(session_id, form_value)
            if toast_type != "success":
                return {"toast": {"type": toast_type, "content": result.get("content", "处理完成")}}
            return {
                "toast": {"type": "success", "content": "模板已创建"},
                "card": {"type": "raw", "data": FeishuCardFactory.processed_create_proof_template_card(template_name, status="confirmed")},
            }

        if action == "cancel_create_proof_template":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            result, toast_type, template_name = self.create_proof_template_skill.cancel(session_id)
            self._dispatch_reply_async(chat_id, result)
            return {
                "toast": {"type": toast_type, "content": "已取消"},
                "card": {"type": "raw", "data": FeishuCardFactory.processed_create_proof_template_card(template_name, status="cancelled")},
            }

        if action == "confirm_create_proof_type":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            proof_type_name = (form_value.get("proof_type_name") or "").strip()
            result, toast_type = self.create_proof_type_skill.confirm(session_id, form_value)
            self._dispatch_reply_async(chat_id, result)
            return {
                "toast": {"type": toast_type, "content": "创建证明类型已处理" if toast_type == "success" else result.get("content", "处理完成")},
                "card": {"type": "raw", "data": FeishuCardFactory.processed_create_proof_type_card(proof_type_name, status="confirmed")},
            }

        if action == "cancel_create_proof_type":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            proof_type_name = (form_value.get("proof_type_name") or "").strip()
            result, toast_type = self.create_proof_type_skill.cancel(session_id)
            self._dispatch_reply_async(chat_id, result)
            return {
                "toast": {"type": toast_type, "content": "已取消"},
                "card": {"type": "raw", "data": FeishuCardFactory.processed_create_proof_type_card(proof_type_name, status="cancelled")},
            }

        if action == "generate_proof_choose_type":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            selected = self._parse_int_id(self._parse_option_value(option_value))
            if selected is None:
                return {"toast": {"type": "warning", "content": "请选择证明类型"}}
            result, toast_type = self.generate_proof_skill.choose_proof_type(session_id, selected)
            if result.get("reply_type") != "card":
                return {"toast": {"type": toast_type, "content": result.get("content", "处理完成")}}
            return {"toast": {"type": toast_type, "content": "已切换证明类型"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "generate_proof_choose_template":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            selected = self._parse_int_id(self._parse_option_value(option_value))
            if selected is None:
                return {"toast": {"type": "warning", "content": "请选择模板"}}
            if reply_message_id:
                self._run_delayed_card_update(
                    reply_message_id,
                    lambda: self.generate_proof_skill.choose_template(session_id, selected)[0],
                )
                return {"toast": {"type": "success", "content": "正在切换模板并加载预览"}}
            result, toast_type = self.generate_proof_skill.choose_template(session_id, selected)
            if result.get("reply_type") != "card":
                return {"toast": {"type": toast_type, "content": result.get("content", "处理完成")}}
            return {"toast": {"type": toast_type, "content": "已切换模板"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "generate_proof_preview_page":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            page_index = self._parse_int_id(action_value.get("page_index"))
            if page_index is None:
                return {"toast": {"type": "warning", "content": "预览页码无效"}}
            if reply_message_id:
                self._run_delayed_card_update(
                    reply_message_id,
                    lambda: self.generate_proof_skill.preview_page(session_id, page_index)[0],
                )
                return {"toast": {"type": "success", "content": "正在切换预览页"}}
            result, toast_type = self.generate_proof_skill.preview_page(session_id, page_index)
            return {"toast": {"type": toast_type, "content": "已切换预览页"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "generate_proof_save":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            result, toast_type = self.generate_proof_skill.save_form(session_id, form_value)
            return {"toast": {"type": toast_type, "content": "信息已更新"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "generate_proof_confirm":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            result, toast_type, confirmed_application_id = self.generate_proof_skill.prepare_confirm(session_id, form_value)
            threading.Thread(
                target=self._confirm_and_send_generate_result,
                args=(chat_id, confirmed_application_id),
                daemon=True,
            ).start()
            return {"toast": {"type": toast_type, "content": "开始生成证明"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "generate_proof_cancel":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            result, toast_type = self.generate_proof_skill.cancel(session_id)
            return {"toast": {"type": toast_type, "content": "已取消本次生成"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "batch_generate_choose_type":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            selected = self._parse_int_id(self._parse_option_value(option_value))
            if selected is None:
                return {"toast": {"type": "warning", "content": "请选择证明类型"}}
            result, toast_type = self.batch_generate_proof_skill.choose_proof_type(session_id, selected)
            return {"toast": {"type": toast_type, "content": "已切换证明类型"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "batch_generate_choose_template":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            selected = self._parse_int_id(self._parse_option_value(option_value))
            if selected is None:
                return {"toast": {"type": "warning", "content": "请选择模板"}}
            result, toast_type, recognized = self.batch_generate_proof_skill.choose_template(session_id, selected)
            if recognized:
                self.batch_generate_proof_skill.send_excel_async_for_session(session_id, chat_id)
            return {"toast": {"type": toast_type, "content": "已切换模板"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "batch_generate_preview_page":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            page_index = self._parse_int_id(action_value.get("page_index"))
            if page_index is None:
                return {"toast": {"type": "warning", "content": "预览页码无效"}}
            result, toast_type = self.batch_generate_proof_skill.preview_page(session_id, page_index)
            return {"toast": {"type": toast_type, "content": "已切换预览页"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "batch_generate_download_excel":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            try:
                excel_path = self.batch_generate_proof_skill.get_excel_path(session_id)
                threading.Thread(target=self._send_processed_template_file, args=(chat_id, str(excel_path)), daemon=True).start()
                return {"toast": {"type": "success", "content": "正在发送识别结果 Excel"}}
            except BizException as exc:
                return {"toast": {"type": "error", "content": exc.message}}

        if action == "batch_generate_download_result":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            try:
                result_path = self.batch_generate_proof_skill.get_result_path(session_id)
                threading.Thread(target=self._send_processed_template_file, args=(chat_id, str(result_path)), daemon=True).start()
                return {"toast": {"type": "success", "content": "正在发送批量结果文件"}}
            except BizException as exc:
                return {"toast": {"type": "error", "content": exc.message}}

        if action == "batch_generate_confirm":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            result, toast_type, batch_id = self.batch_generate_proof_skill.confirm(session_id)
            self.batch_generate_proof_skill.run_generation_async(batch_id)
            if reply_message_id:
                threading.Thread(target=self._update_batch_generate_progress, args=(reply_message_id, batch_id), daemon=True).start()
            threading.Thread(target=self._send_batch_generate_result_when_ready, args=(chat_id, batch_id), daemon=True).start()
            return {"toast": {"type": toast_type, "content": "开始批量生成证明"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "batch_generate_cancel":
            if session_id is None:
                return {"toast": {"type": "error", "content": "缺少会话标识"}}
            result, toast_type = self.batch_generate_proof_skill.cancel(session_id)
            return {"toast": {"type": toast_type, "content": "已取消本次批量生成"}, "card": {"type": "raw", "data": result["content"]}}

        if action == "select_proof_type":
            if application_id is None:
                return {"toast": {"type": "error", "content": "缺少申请单标识"}}
            selected = self._parse_option_value(option_value)
            result = self.app_service.select_proof_type(application_id, int(selected))
            self._dispatch_reply_async(chat_id, result)
            return {"toast": {"type": "success", "content": "已选择证明类型"}}

        if action == "select_template":
            if application_id is None:
                return {"toast": {"type": "error", "content": "缺少申请单标识"}}
            selected = self._parse_option_value(option_value)
            result = self.app_service.select_template(application_id, int(selected))
            self._dispatch_reply_async(chat_id, result)
            return {"toast": {"type": "success", "content": "已选择模板"}}

        if action == "fill_fields":
            if application_id is None:
                return {"toast": {"type": "error", "content": "缺少申请单标识"}}
            result = self.app_service.fill_fields(application_id, form_value)
            self._dispatch_reply_async(chat_id, result)
            return {"toast": {"type": "success", "content": "信息已提交"}}

        if action == "confirm_generate":
            if application_id is None:
                return {"toast": {"type": "error", "content": "缺少申请单标识"}}
            application = self.app_service.confirm_generate(application_id)
            threading.Thread(
                target=self._send_generate_result,
                args=(chat_id, application_id, application.application_no, application.generated_zip_path),
                daemon=True,
            ).start()
            return {"toast": {"type": "success", "content": "开始生成并回传证明"}}

        if action == "cancel_application":
            if application_id is None:
                return {"toast": {"type": "error", "content": "缺少申请单标识"}}
            application = self.app_service.cancel(application_id)
            if chat_id:
                threading.Thread(
                    target=self.client.reply_text,
                    args=(chat_id, f"申请单 {application.application_no} 已取消"),
                    daemon=True,
                ).start()
            return {"toast": {"type": "warning", "content": "申请已取消"}}

        return {"toast": {"type": "info", "content": "未处理的交互动作"}}

    def _dispatch_reply(self, chat_id: str, result: dict, reply_message_id: str | None = None) -> None:
        if not chat_id and not reply_message_id:
            logger.warning("skip dispatch because chat_id and reply_message_id are both empty")
            return
        try:
            if result.get("reply_type") == "card":
                if reply_message_id:
                    logger.info("reply card to message_id=%s", reply_message_id)
                    self.client.reply_card_to_message(reply_message_id, result["content"])
                else:
                    logger.info("reply card to chat_id=%s", chat_id)
                    self.client.reply_card(chat_id, result["content"])
            else:
                if reply_message_id:
                    logger.info("reply text to message_id=%s", reply_message_id)
                    self.client.reply_text_to_message(reply_message_id, result.get("content", ""))
                else:
                    logger.info("reply text to chat_id=%s", chat_id)
                    self.client.reply_text(chat_id, result.get("content", ""))
        except Exception as exc:
            logger.exception("dispatch reply failed: %s", exc)
            raise

    def _dispatch_reply_async(self, chat_id: str, result: dict, reply_message_id: str | None = None) -> None:
        threading.Thread(
            target=self._dispatch_reply,
            args=(chat_id, result, reply_message_id),
            daemon=True,
        ).start()

    def _run_reply_builder_async(self, chat_id: str, builder, reply_message_id: str | None = None) -> None:
        def worker() -> None:
            try:
                result = builder()
            except Exception as exc:
                logger.exception("async reply builder failed: %s", exc)
                result = {"reply_type": "text", "content": f"处理失败：{exc}"}
            self._dispatch_reply(chat_id, result, reply_message_id=reply_message_id)

        threading.Thread(target=worker, daemon=True).start()

    def _run_delayed_card_update(self, message_id: str, builder) -> None:
        def worker() -> None:
            try:
                result = builder()
                if result.get("reply_type") != "card":
                    logger.warning("skip delayed card update because reply_type=%s", result.get("reply_type"))
                    return
                self.client.update_message_card(message_id, result["content"])
                logger.info("delayed card update success message_id=%s", message_id)
            except Exception as exc:
                logger.exception("delayed card update failed: %s", exc)

        threading.Thread(target=worker, daemon=True).start()

    def _send_generate_result(self, chat_id: str, application_id: int, application_no: str | None, zip_path: str | None) -> None:
        if not chat_id:
            logger.warning("skip generate result because chat_id empty")
            return
        target_zip_path = zip_path
        if not target_zip_path:
            db = SessionLocal()
            try:
                service = FeishuService(db)
                detail = service.app_service.get(application_id)
                target_zip_path = detail.generated_zip_path
            finally:
                db.close()
        if target_zip_path and Path(target_zip_path).exists():
            upload = self.client.upload_file(target_zip_path)
            file_key = upload.get("file_key")
            if file_key:
                self.client.reply_file(chat_id, file_key)

    def _update_batch_generate_progress(self, message_id: str, batch_id: int) -> None:
        if not message_id:
            return
        last_signature = ""
        time.sleep(1)
        for _ in range(100):
            db = SessionLocal()
            done = False
            try:
                service = FeishuService(db)
                detail = service.batch_generate_proof_skill.batch_service.get(batch_id)
                items = detail.items
                signature = "|".join(
                    [
                        str(detail.status),
                        str(detail.total_count),
                        str(detail.success_count),
                        str(detail.failed_count),
                        ",".join(f"{item.id}:{item.status}:{item.error_message or ''}" for item in items),
                    ]
                )
                if signature != last_signature:
                    card = BatchGenerateProofCardFactory.progress_card(detail, items)
                    self.client.update_message_card(message_id, card)
                    last_signature = signature
                done = detail.status in {"COMPLETED", "PARTIAL_FAILED", "FAILED"}
            except Exception as exc:
                logger.exception("update batch generate progress failed: %s", exc)
            finally:
                db.close()
            if done:
                return
            time.sleep(3)

    def _send_batch_generate_result_when_ready(self, chat_id: str, batch_id: int) -> None:
        if not chat_id:
            return
        target_zip_path = None
        for _ in range(120):
            db = SessionLocal()
            try:
                service = FeishuService(db)
                detail = service.batch_generate_proof_skill.batch_service.get(batch_id)
                if detail.result_zip_path and Path(detail.result_zip_path).exists():
                    target_zip_path = detail.result_zip_path
                    break
            except Exception as exc:
                logger.exception("poll batch generate result failed: %s", exc)
                break
            finally:
                db.close()
            time.sleep(2)
        if target_zip_path and Path(target_zip_path).exists():
            upload = self.client.upload_file(target_zip_path)
            file_key = upload.get("file_key")
            if file_key:
                self.client.reply_file(chat_id, file_key)
        else:
            self.client.reply_text(chat_id, "批量生成仍在处理中，可稍后点击卡片下载结果文件。")

    def _confirm_and_send_generate_result(self, chat_id: str, application_id: int) -> None:
        target_zip_path = None
        db = SessionLocal()
        try:
            service = FeishuService(db)
            application = service.app_service.confirm_generate(application_id)
            target_zip_path = getattr(application, "generated_zip_path", None)
        except Exception as exc:
            logger.exception("confirm generate failed: %s", exc)
            if chat_id:
                try:
                    self.client.reply_text(chat_id, f"证明生成失败：{exc}")
                except Exception:
                    logger.exception("send generate failure text failed")
            return
        finally:
            db.close()
        self._send_generate_result(chat_id, application_id, None, target_zip_path)

    @staticmethod
    def parse_message_text(raw_content: str | None) -> str:
        if not raw_content:
            return ""
        try:
            if isinstance(raw_content, str):
                return json.loads(raw_content).get("text", "")
        except json.JSONDecodeError:
            return raw_content or ""
        return raw_content or ""

    @staticmethod
    def parse_message_file(raw_content: str | None) -> dict:
        if not raw_content:
            return {}
        try:
            data = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
            return {
                "file_key": data.get("file_key", ""),
                "file_name": data.get("file_name", ""),
            }
        except Exception:
            return {}

    @staticmethod
    def parse_message_image(raw_content: str | None) -> dict:
        if not raw_content:
            return {}
        try:
            data = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
            return {
                "image_key": data.get("image_key", ""),
            }
        except Exception:
            return {}

    @staticmethod
    def parse_message_post(raw_content: str | None) -> dict:
        if not raw_content:
            return {"text": "", "image_keys": []}
        try:
            data = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
        except Exception:
            return {"text": raw_content or "", "image_keys": []}

        texts: list[str] = []
        image_keys: list[str] = []

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                text = node.get("text") or node.get("un_escape_text")
                if isinstance(text, str) and text.strip():
                    texts.append(text.strip())

                image_key = node.get("image_key") or node.get("img_key")
                if isinstance(image_key, str) and image_key:
                    image_keys.append(image_key)

                for value in node.values():
                    if isinstance(value, (dict, list)):
                        walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(data)
        return {"text": "\n".join(texts).strip(), "image_keys": image_keys}

    @staticmethod
    def _extract_chat_id(payload: dict) -> str:
        return payload.get("open_chat_id") or payload.get("context", {}).get("open_chat_id") or payload.get("context", {}).get("chat_id") or payload.get("chat_id") or ""

    @staticmethod
    def _extract_open_id(payload: dict) -> str:
        operator = payload.get("operator", {}) or {}
        operator_id = operator.get("operator_id", {}) or {}
        return operator_id.get("open_id") or payload.get("open_id") or ""

    @staticmethod
    def _extract_reply_message_id(payload: dict) -> str:
        context = payload.get("context", {}) or {}
        return context.get("open_message_id") or payload.get("open_message_id") or payload.get("message_id") or ""

    @staticmethod
    def _extract_card_token(payload: dict) -> str:
        action = payload.get("action", {}) or {}
        context = payload.get("context", {}) or {}
        return (
            payload.get("token")
            or action.get("token")
            or context.get("token")
            or ""
        )

    @staticmethod
    def _parse_option_value(option_value: Any) -> str:
        if isinstance(option_value, dict):
            return str(option_value.get("value", ""))
        return str(option_value or "")

    @staticmethod
    def _parse_int_id(value: Any) -> int | None:
        try:
            if value in (None, ""):
                return None
            return int(value)
        except (TypeError, ValueError):
            return None

    def _send_processed_template_file(self, chat_id: str, template_path: str) -> None:
        try:
            upload = self.client.upload_file(template_path)
            file_key = upload.get("file_key")
            if not file_key:
                self.client.reply_text(chat_id, "处理后的模板上传失败，请稍后重试。")
                return
            self.client.reply_file(chat_id, file_key)
        except Exception as exc:
            logger.exception("send processed template file failed: %s", exc)
            try:
                self.client.reply_text(chat_id, f"处理后的模板发送失败：{exc}")
            except Exception:
                logger.exception("send processed template failure text failed")

    @staticmethod
    def _build_capability_reply(capability: str | None) -> dict:
        if capability == "create_proof_type":
            return {"reply_type": "text", "content": "请问需要创建的证明类型的名字是什么？"}
        if capability == "create_proof_template":
            return {"reply_type": "text", "content": "你现在要创建证明模板，请先选择证明类型并上传 Word 模板。"}
        if capability == "query_proof_template":
            return {"reply_type": "text", "content": "你现在要查询证明模板。"}
        if capability == "generate_proof":
            return {"reply_type": "text", "content": "你现在要生成证明文件。你可以直接说：我要开在职证明。"}
        return {"reply_type": "card", "content": FeishuCardFactory.capability_chooser_card()}

