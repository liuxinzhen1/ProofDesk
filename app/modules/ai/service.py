import json

import httpx

from app.core.config import settings
from app.modules.ai.schemas import AIExtractionResult, AIIntentResult


class AIService:
    def detect_intent(self, message: str) -> AIIntentResult:
        prompt = (
            "你是证明开具系统的意图识别器。"
            "请只返回 JSON: {\"intent\":\"CREATE_PROOF|SUPPLY_INFO|SELECT_TEMPLATE|CONFIRM_GENERATE|QUERY_PROGRESS|CANCEL_TASK|UNKNOWN\",\"confidence\":0-1,\"reason\":\"...\"}。"
            f"用户消息: {message}"
        )
        result = self._call_json(prompt)
        return AIIntentResult.model_validate(result or self._fallback_intent(message))

    def extract_fields(self, message: str) -> AIExtractionResult:
        prompt = (
            "你是证明开具系统的信息抽取器。"
            "请只返回 JSON，格式为"
            "{\"proof_type_name\":null,\"target_employee_name\":null,\"fields\":{\"purpose\":null,\"language\":null,\"salary_type\":null,\"issue_date\":null,\"addressee\":null,\"company_name\":null,\"position\":null}}。"
            f"用户消息: {message}"
        )
        result = self._call_json(prompt)
        if result:
            return AIExtractionResult.model_validate(result)
        return AIExtractionResult.model_validate(self._fallback_extract(message))

    def build_follow_up_question(self, missing_fields: list[str], current_data: dict) -> str:
        prompt = (
            "你是证明开具系统的补问文案助手。"
            "请根据缺失字段，生成一句简洁中文追问。只返回 JSON: {\"question\":\"...\"}。"
            f"缺失字段: {missing_fields}; 已有信息: {current_data}"
        )
        result = self._call_json(prompt)
        if result and result.get("question"):
            return result["question"]
        return f"还需要补充以下信息后才能生成证明: {', '.join(missing_fields)}。"

    def _call_json(self, prompt: str) -> dict | None:
        if not settings.deepseek_api_key:
            return None
        payload = {
            "model": settings.deepseek_model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "你必须只输出可解析 JSON，不允许输出额外文本。"},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            with httpx.Client(timeout=settings.deepseek_timeout_seconds) as client:
                response = client.post(
                    f"{settings.deepseek_api_base}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                return json.loads(content)
        except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError):
            return None

    def _fallback_intent(self, message: str) -> dict:
        if "取消" in message:
            return {"intent": "CANCEL_TASK", "confidence": 0.9, "reason": "命中取消关键词"}
        if "进度" in message or "状态" in message:
            return {"intent": "QUERY_PROGRESS", "confidence": 0.8, "reason": "命中进度关键词"}
        if "确认" in message or "生成吧" in message:
            return {"intent": "CONFIRM_GENERATE", "confidence": 0.7, "reason": "命中确认关键词"}
        if "开" in message and "证明" in message:
            return {"intent": "CREATE_PROOF", "confidence": 0.8, "reason": "命中开证明关键词"}
        return {"intent": "SUPPLY_INFO", "confidence": 0.4, "reason": "默认补充信息"}

    def _fallback_extract(self, message: str) -> dict:
        proof_type_name = None
        if "在职" in message:
            proof_type_name = "在职证明"
        elif "离职" in message:
            proof_type_name = "离职证明"
        elif "薪资" in message:
            proof_type_name = "薪资证明"
        elif "入职" in message:
            proof_type_name = "入职证明"
        return {"proof_type_name": proof_type_name, "target_employee_name": None, "fields": {}}
