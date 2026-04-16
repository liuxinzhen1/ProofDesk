import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import httpx

from app.core.config import settings
from app.core.exception import BizException


class FeishuClient:
    _cached_token: str | None = None
    _cached_token_expire_at: datetime | None = None

    def reply_text(self, receive_id: str, text: str, receive_id_type: str | None = None) -> dict:
        payload = {
            "receive_id": receive_id,
            "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
        }
        return self._post_message(payload, receive_id_type or settings.feishu_receive_id_type)

    def reply_card(self, receive_id: str, card: dict, receive_id_type: str | None = None) -> dict:
        payload = {
            "receive_id": receive_id,
            "msg_type": "interactive",
            "content": json.dumps(card, ensure_ascii=False),
        }
        return self._post_message(payload, receive_id_type or settings.feishu_receive_id_type)

    def reply_file(self, receive_id: str, file_key: str, receive_id_type: str | None = None) -> dict:
        payload = {
            "receive_id": receive_id,
            "msg_type": "file",
            "content": json.dumps({"file_key": file_key}, ensure_ascii=False),
        }
        return self._post_message(payload, receive_id_type or settings.feishu_receive_id_type)

    def reply_text_to_message(self, message_id: str, text: str) -> dict:
        payload = {
            "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
        }
        return self._reply_message(message_id, payload)

    def reply_card_to_message(self, message_id: str, card: dict) -> dict:
        payload = {
            "msg_type": "interactive",
            "content": json.dumps(card, ensure_ascii=False),
        }
        return self._reply_message(message_id, payload)

    def reply_file_to_message(self, message_id: str, file_key: str) -> dict:
        payload = {
            "msg_type": "file",
            "content": json.dumps({"file_key": file_key}, ensure_ascii=False),
        }
        return self._reply_message(message_id, payload)

    def delayed_update_card(self, token: str, card: dict, open_ids: list[str] | None = None) -> dict:
        payload = {"token": token, "card": card}
        if open_ids:
            payload["card"] = {"open_ids": open_ids, **card}
        return self._request("POST", "/open-apis/interactive/v1/card/update", json=payload)

    def update_message_card(self, message_id: str, card: dict) -> dict:
        payload = {
            "content": json.dumps(card, ensure_ascii=False),
        }
        return self._request("PATCH", f"/open-apis/im/v1/messages/{message_id}", json=payload)

    def add_message_reaction(self, message_id: str, emoji_type: str | None = None) -> dict:
        payload = {
            "reaction_type": {
                "emoji_type": emoji_type or settings.feishu_processing_emoji_type,
            }
        }
        return self._request("POST", f"/open-apis/im/v1/messages/{message_id}/reactions", json=payload)

    def delete_message_reaction(self, message_id: str, reaction_id: str) -> dict:
        return self._request("DELETE", f"/open-apis/im/v1/messages/{message_id}/reactions/{reaction_id}")

    def upload_file(self, file_path: str, file_type: str = "stream") -> dict:
        with open(file_path, "rb") as fp:
            files = {"file": (Path(file_path).name, fp)}
            data = {"file_name": Path(file_path).name, "file_type": file_type}
            return self._request("POST", "/open-apis/im/v1/files", data=data, files=files)

    def upload_image(self, image_path: str, image_type: str = "message") -> dict:
        with open(image_path, "rb") as fp:
            files = {"image": (Path(image_path).name, fp)}
            data = {"image_type": image_type}
            return self._request("POST", "/open-apis/im/v1/images", data=data, files=files)

    def get_file_detail(self, file_key: str, message_id: str | None = None) -> dict:
        response = self._get_file_response(file_key, message_id=message_id)
        return {
            "file_name": self._parse_downloaded_file_name(response) or "",
            "content_type": response.headers.get("content-type", ""),
            "content_length": response.headers.get("content-length", ""),
        }

    def download_file(self, file_key: str, target_path: str, message_id: str | None = None) -> Path:
        response = self._get_file_response(file_key, message_id=message_id)
        path = Path(target_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(response.content)
        return path

    def get_image_content(self, image_key: str, message_id: str) -> tuple[bytes, str]:
        response = self._get_message_resource_response(message_id, image_key, resource_type="image")
        return response.content, response.headers.get("content-type", "image/png") or "image/png"

    def get_tenant_access_token(self) -> str:
        if settings.feishu_tenant_access_token:
            return settings.feishu_tenant_access_token
        if self._cached_token and self._cached_token_expire_at and datetime.now() < self._cached_token_expire_at:
            return self._cached_token
        if not settings.feishu_app_id or not settings.feishu_app_secret:
            raise BizException("缺少飞书应用凭证 FEISHU_APP_ID / FEISHU_APP_SECRET", 500, "FEISHU_CREDENTIAL_MISSING")
        response = self._request(
            "POST",
            "/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": settings.feishu_app_id, "app_secret": settings.feishu_app_secret},
            with_auth=False,
        )
        token = response.get("tenant_access_token")
        expire = int(response.get("expire", settings.feishu_token_cache_seconds))
        if not token:
            raise BizException("获取飞书 tenant_access_token 失败", 500, "FEISHU_TOKEN_FETCH_FAILED")
        self._cached_token = token
        self._cached_token_expire_at = datetime.now() + timedelta(seconds=max(expire - 60, 60))
        return token

    def _post_message(self, payload: dict, receive_id_type: str) -> dict:
        return self._request("POST", f"/open-apis/im/v1/messages?receive_id_type={receive_id_type}", json=payload)

    def _reply_message(self, message_id: str, payload: dict) -> dict:
        return self._request("POST", f"/open-apis/im/v1/messages/{message_id}/reply", json=payload)

    def _request(self, method: str, path: str, json: dict | None = None, data: dict | None = None, files: dict | None = None, with_auth: bool = True) -> dict:
        headers = {}
        if with_auth:
            headers["Authorization"] = f"Bearer {self.get_tenant_access_token()}"
        with httpx.Client(timeout=30.0) as client:
            response = client.request(method, f"{settings.feishu_api_base}{path}", headers=headers, json=json, data=data, files=files)
            result = response.json()
            if response.status_code >= 400:
                raise BizException(f"飞书接口调用失败: status={response.status_code}, body={result}", 500, "FEISHU_API_ERROR")
            if result.get("code") not in (0, None):
                raise BizException(f"飞书接口调用失败: {result.get('msg')}, body={result}", 500, "FEISHU_API_ERROR")
            return result.get("data", result)

    def _get_file_response(self, file_key: str, message_id: str | None = None) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.get_tenant_access_token()}"}
        if message_id:
            return self._get_message_resource_response(message_id, file_key, resource_type="file")
        url = f"{settings.feishu_api_base}/open-apis/im/v1/files/{file_key}"
        with httpx.Client(timeout=60.0) as client:
            response = client.get(url, headers=headers)
            if response.status_code >= 400:
                body = response.text
                raise BizException(f"飞书文件下载失败: status={response.status_code}, body={body}", 500, "FEISHU_FILE_DOWNLOAD_FAILED")
            return response

    def _get_message_resource_response(self, message_id: str, resource_key: str, resource_type: str) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.get_tenant_access_token()}"}
        url = f"{settings.feishu_api_base}/open-apis/im/v1/messages/{message_id}/resources/{resource_key}"
        with httpx.Client(timeout=60.0) as client:
            response = client.get(url, headers=headers, params={"type": resource_type})
            if response.status_code >= 400:
                body = response.text
                raise BizException(f"飞书资源下载失败: status={response.status_code}, body={body}", 500, "FEISHU_RESOURCE_DOWNLOAD_FAILED")
            return response

    @staticmethod
    def _parse_downloaded_file_name(response: httpx.Response) -> str | None:
        content_disposition = response.headers.get("content-disposition", "")
        if not content_disposition:
            return None
        utf8_match = re.search(r"filename\\*=UTF-8''([^;]+)", content_disposition, flags=re.IGNORECASE)
        if utf8_match:
            return Path(unquote(utf8_match.group(1))).name
        plain_match = re.search(r'filename="?([^";]+)"?', content_disposition, flags=re.IGNORECASE)
        if plain_match:
            return plain_match.group(1)
        return None
