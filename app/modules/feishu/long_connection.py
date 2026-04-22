import asyncio
import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from lark_oapi.event.callback.model.p2_card_action_trigger import P2CardActionTriggerResponse

from app.core.config import settings
from app.core.database import SessionLocal
from app.modules.feishu.service import FeishuService

logger = logging.getLogger("proofdesk.feishu.ws")
if not logger.handlers:
    log_path = Path("feishu-runtime.log").resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


class FeishuLongConnectionRunner:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._started = False
        self._processed_message_ids: dict[str, datetime] = {}
        self._recent_message_keys: dict[str, datetime] = {}
        self._processed_lock = threading.Lock()
        self._dedupe_ttl = timedelta(minutes=10)
        self._recent_same_message_ttl = timedelta(seconds=8)

    def start(self) -> None:
        if not settings.feishu_enable_long_connection:
            logger.info("long connection disabled")
            return
        if not settings.feishu_app_id or not settings.feishu_app_secret:
            logger.warning("missing feishu app credential")
            return
        if self._started:
            logger.info("long connection already started")
            return
        self._thread = threading.Thread(target=self._run, name="feishu-long-connection", daemon=True)
        self._thread.start()
        self._started = True
        logger.info("long connection thread started")

    def _run(self) -> None:
        try:
            import lark_oapi as lark
            import lark_oapi.ws as ws
            import lark_oapi.ws.client as ws_client_module

            thread_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(thread_loop)
            ws_client_module.loop = thread_loop

            event_handler = lark.EventDispatcherHandler.builder("", "") \
                .register_p2_im_message_receive_v1(self._on_message_receive) \
                .register_p2_card_action_trigger(self._on_card_action) \
                .build()

            client = ws.Client(
                settings.feishu_app_id,
                settings.feishu_app_secret,
                event_handler=event_handler,
                log_level=lark.LogLevel.DEBUG,
            )
            logger.info("starting feishu ws client")
            client.start()
        except Exception as exc:
            logger.exception("feishu ws runner crashed: %s", exc)

    def _on_message_receive(self, data: Any) -> None:
        logger.info("message receive callback triggered data_type=%s", type(data).__name__)
        event = getattr(data, "event", None)
        if event is None or getattr(event, "message", None) is None:
            logger.warning("message event empty")
            return
        message = event.message
        message_type = getattr(message, "message_type", None)
        sender = getattr(event, "sender", None)
        sender_id = getattr(sender, "sender_id", None)
        open_id = getattr(sender_id, "open_id", None)
        chat_id = getattr(message, "chat_id", None)
        message_id = getattr(message, "message_id", None)
        raw_content = getattr(message, "content", None)
        if not open_id or not chat_id or not message_id:
            logger.warning("missing open_id or chat_id or message_id")
            return
        dedupe_content = FeishuService.parse_message_text(raw_content) if message_type == "text" else str(raw_content or "")
        duplicate_reason = self._get_duplicate_reason(message_id, open_id, dedupe_content)
        if duplicate_reason:
            logger.info("skip duplicate message_id=%s reason=%s", message_id, duplicate_reason)
            return

        db = SessionLocal()
        reaction_id = None
        try:
            service = FeishuService(db)
            reaction = service.client.add_message_reaction(message_id)
            reaction_id = reaction.get("reaction_id")
            logger.info("processing reaction added message_id=%s reaction_id=%s", message_id, reaction_id)
            if message_type == "text":
                content = FeishuService.parse_message_text(raw_content)
                service.handle_message(open_id, chat_id, content, reply_message_id=message_id)
            elif message_type == "image":
                image_info = FeishuService.parse_message_image(raw_content)
                service.handle_image_message(
                    open_id,
                    chat_id,
                    image_info.get("image_key", ""),
                    reply_message_id=message_id,
                )
            elif message_type == "file":
                file_info = FeishuService.parse_message_file(raw_content)
                service.handle_file_message(
                    open_id,
                    chat_id,
                    file_info.get("file_key", ""),
                    file_info.get("file_name", ""),
                    reply_message_id=message_id,
                )
            elif message_type == "post":
                service.handle_post_message(open_id, chat_id, raw_content, reply_message_id=message_id)
            else:
                logger.info("skip unsupported message type=%s", message_type)
        except Exception as exc:
            logger.exception("handle message receive failed: %s", exc)
            try:
                service = FeishuService(db)
                service.client.reply_text_to_message(message_id, f"处理失败：{exc}")
            except Exception as reply_exc:
                logger.exception("reply error message failed: %s", reply_exc)
        finally:
            if reaction_id:
                try:
                    service = FeishuService(db)
                    service.client.delete_message_reaction(message_id, reaction_id)
                    logger.info("processing reaction deleted message_id=%s reaction_id=%s", message_id, reaction_id)
                except Exception as exc:
                    logger.exception("delete processing reaction failed: %s", exc)
            db.close()

    @staticmethod
    def _on_card_action(data: Any) -> P2CardActionTriggerResponse:
        logger.info("card action callback triggered data_type=%s", type(data).__name__)
        db = SessionLocal()
        try:
            service = FeishuService(db)
            return service.handle_long_connection_card_action(data)
        except Exception as exc:
            logger.exception("handle card action failed: %s", exc)
            return P2CardActionTriggerResponse({"toast": {"type": "error", "content": f"系统异常: {exc}"}})
        finally:
            db.close()

    def _get_duplicate_reason(self, message_id: str, open_id: str, content: str) -> str | None:
        now = datetime.now()
        normalized_content = (content or "").strip()
        content_key = f"{open_id}::{normalized_content}"
        with self._processed_lock:
            expired_message_ids = [mid for mid, expire_at in self._processed_message_ids.items() if expire_at <= now]
            for expired_id in expired_message_ids:
                self._processed_message_ids.pop(expired_id, None)

            expired_content_keys = [key for key, expire_at in self._recent_message_keys.items() if expire_at <= now]
            for expired_key in expired_content_keys:
                self._recent_message_keys.pop(expired_key, None)

            if message_id in self._processed_message_ids:
                return "message_id"
            if normalized_content and content_key in self._recent_message_keys:
                return "same_sender_same_content"

            self._processed_message_ids[message_id] = now + self._dedupe_ttl
            if normalized_content:
                self._recent_message_keys[content_key] = now + self._recent_same_message_ttl
            return None


long_connection_runner = FeishuLongConnectionRunner()
