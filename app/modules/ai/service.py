import json
import logging
import re
import time
from typing import Any

import httpx

from app.core.config import settings
from app.modules.ai.schemas import AIExtractionResult, AIIntentResult, AIProofSelectionResult, AITemplateFillResult
from app.modules.feishu.session.dto import CreateProofTypeSkillDecision, ProofTypeNameExtractionResult

logger = logging.getLogger("proofdesk.feishu")


class AIService:
    RETRYABLE_STATUS_CODES = {408, 409, 425, 429, 500, 502, 503, 504}
    MAX_RETRIES = 3

    def detect_intent(self, message: str) -> AIIntentResult:
        prompt = (
            "你是证明开具系统的意图识别器。"
            "请只返回 JSON: {\"intent\":\"CREATE_PROOF|SUPPLY_INFO|SELECT_TEMPLATE|CONFIRM_GENERATE|QUERY_PROGRESS|CANCEL_TASK|UNKNOWN\",\"confidence\":0-1,\"reason\":\"...\"}。"
            f"用户消息: {message}"
        )
        result = self._call_json(prompt)
        return AIIntentResult.model_validate(result or self._fallback_intent(message))

    def detect_capability(self, message: str) -> dict[str, Any]:
        prompt = (
            "你是飞书证明助手的能力路由识别器。"
            "请判断这条用户消息最应该进入哪条能力链。"
            "只返回 JSON："
            "{\"capability\":\"create_proof_type|create_proof_template|query_proof_template|generate_proof|unknown\",\"confidence\":0,\"reason\":\"\"}。"
            "规则："
            "1. 请优先判断最可能的能力链。"
            "2. 如果能看出用户主要是在创建类型、创建模板、查询模板、生成证明中的哪一种，就直接返回对应 capability。"
            "3. 只有在确实无法判断时，才返回 unknown。"
            "4. create_proof_type 表示用户要新增一种证明类型。"
            "5. create_proof_template 表示用户要创建、上传、配置、制作、建立证明模板。"
            "6. query_proof_template 表示用户要查看、查询、浏览现有证明模板。"
            "7. generate_proof 表示用户要开具、生成某份证明。"
            "8. 对于口语化、简写、不完整但方向明显的说法，也可以按最可能意图判断。"
            "例如：我要建模板、我要建模版、帮我做个模板，通常应识别为 create_proof_template。"
            "例如：开个证明、帮我开证明、弄个证明，通常应识别为 generate_proof。"
            f"用户消息: {message}"
        )
        result = self._call_json(prompt)
        logger.info("ai capability raw_result=%s message=%s", result, message)
        if isinstance(result, dict):
            capability = str(result.get("capability") or "unknown").strip()
            confidence = result.get("confidence", 0)
            if capability in {"create_proof_type", "create_proof_template", "query_proof_template", "generate_proof", "unknown"}:
                try:
                    confidence_value = float(confidence)
                except (TypeError, ValueError):
                    confidence_value = 0.0
                normalized_result = {
                    "capability": capability,
                    "confidence": confidence_value,
                    "reason": str(result.get("reason") or ""),
                }
                logger.info("ai capability normalized_result=%s message=%s", normalized_result, message)
                return normalized_result
        fallback_result = {"capability": "unknown", "confidence": 0.0, "reason": "fallback_unknown"}
        logger.info("ai capability fallback_result=%s message=%s", fallback_result, message)
        return fallback_result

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

    def extract_template_fields(
        self,
        message: str,
        template_fields: list[str],
        current_data: dict | None = None,
        template_context: dict[str, Any] | None = None,
    ) -> AITemplateFillResult:
        current_data = current_data or {}
        template_context = template_context or {}
        ordered_fields = [str(field) for field in template_fields]
        current_template_values = {field: current_data.get(field, "") for field in ordered_fields}
        missing_fields = [field for field in ordered_fields if not current_data.get(field)]
        prompt = (
            "你是证明开具系统的信息补齐助手。"
            "请根据用户这次输入、模板正文上下文、模板变量列表、当前已有信息，识别应该回填到现有模板变量中的值。"
            "只返回 JSON，格式为"
            "{\"fields\":{},\"missing_fields\":[],\"question\":\"...\",\"document_name\":null}。"
            "规则："
            "1. 你只能使用模板变量列表中的字段名，绝对不能新增字段、改写字段名、翻译字段名、扩展字段名。"
            "2. fields 必须返回模板变量列表里的全部字段；有值就填字符串，没有值就填空字符串。"
            "3. 优先依据模板正文中的段落、符号、相邻变量、字段命名来理解每个变量的含义。"
            "4. 如果用户本轮输入无法确定某个变量，就保持该变量为空字符串，不要猜。"
            "5. missing_fields 只返回 fields 中仍为空字符串的模板变量。"
            "6. question 用一句简洁中文，优先追问最关键的缺失信息。"
            "7. document_name 给一个适合最终文件名的简洁建议，不要带扩展名。"
            f"模板名称: {template_context.get('template_name', '')}。"
            f"模板文件: {template_context.get('template_file_name', '')}。"
            f"模板变量列表: {ordered_fields}。"
            f"模板当前变量值: {current_template_values}。"
            f"当前缺失变量: {missing_fields}。"
            f"模板正文上下文: {template_context.get('template_text', '')}。"
            f"用户本轮输入: {message}"
        )
        result = self._call_json(prompt)
        if result:
            parsed = AITemplateFillResult.model_validate(result)
            normalized_fields: dict[str, str] = {}
            for field in ordered_fields:
                value = parsed.fields.get(field, current_template_values.get(field, ""))
                normalized_fields[field] = "" if value in (None, "") else str(value).strip()
            parsed.fields = normalized_fields
            parsed.missing_fields = [field for field in ordered_fields if not normalized_fields.get(field)]
            if parsed.document_name:
                parsed.document_name = parsed.document_name.strip()
            return parsed

        merged = {field: current_template_values.get(field, "") for field in ordered_fields}
        return AITemplateFillResult(
            fields=merged,
            missing_fields=[field for field in ordered_fields if not merged.get(field)],
            question=self.build_follow_up_question(missing_fields, merged) if missing_fields else "信息已经补充完整，请确认生成。",
            document_name=self.suggest_document_name(merged),
        )

    def suggest_document_name(self, data: dict, proof_type_name: str | None = None) -> str:
        employee_name = str(data.get("employee_name") or data.get("target_employee_name") or "").strip()
        issue_date = str(data.get("issue_date") or "").strip().replace("/", "-")
        normalized_proof_type = (proof_type_name or data.get("proof_type_name") or "证明文件").strip() or "证明文件"
        parts = [normalized_proof_type]
        if employee_name:
            parts.append(employee_name)
        if issue_date:
            parts.append(issue_date)
        return "-".join(parts)

    def select_proof_type_and_template(self, message: str, proof_catalog: list[dict[str, Any]]) -> AIProofSelectionResult:
        prompt = (
            "你是证明开具系统的证明类型与模板匹配助手。"
            "请根据用户这一次输入，从系统当前已有的证明类型和模板关系中，选出最合适的证明类型和模板。"
            "只能从现有名称中选择，不能编造新名称，模板必须属于对应的证明类型。"
            "只返回 JSON："
            "{\"proof_type_name\":null,\"template_name\":null,\"confidence\":0,\"reason\":\"\"}。"
            "规则："
            "1. 能明确判断时，尽量同时给出证明类型和模板。"
            "2. 只能判断证明类型时，template_name 返回 null。"
            "3. 无法可靠判断时，两者都返回 null。"
            "4. proof_type_name 和 template_name 必须与系统已有名称完全一致。"
            f"系统当前可用关系: {proof_catalog}。"
            f"用户输入: {message}"
        )
        result = self._call_json(prompt)
        if result:
            try:
                return AIProofSelectionResult.model_validate(result)
            except Exception:
                pass
        return self._fallback_select_proof_type_and_template(message, proof_catalog)

    def extract_proof_type_name(self, message: str) -> str | None:
        prompt = (
            "你是证明类型名称提取器。"
            "请只提取用户要新建的证明类型名称。"
            "只返回 JSON：{\"proof_type_name\": null}。"
            "如果用户没有明确给出名称、在开玩笑、反问、让你猜、或者信息不足，必须返回 null。"
            "不要猜测，不要补全，不要解释。"
            f"用户消息: {message}"
        )
        result = self._call_json(prompt)
        if result:
            parsed = ProofTypeNameExtractionResult.model_validate(result)
            if parsed.proof_type_name:
                return parsed.proof_type_name.strip()
            return None
        return self._fallback_extract_proof_type_name(message)

    def run_create_proof_type_skill(
        self,
        skill_markdown: str,
        current_state: str,
        user_message: str,
        context: dict | None = None,
    ) -> CreateProofTypeSkillDecision:
        runtime_input = json.dumps(
            {"current_state": current_state, "user_message": user_message, "context": context or {}},
            ensure_ascii=False,
        )
        prompt = (
            "下面是一份给数字员工内部使用的 skill 操作说明书。"
            "你必须严格按照这份 skill 的规则做决策。"
            "只返回 JSON，不允许输出解释。\n\n"
            f"[SKILL]\n{skill_markdown}\n\n"
            f"[RUNTIME_INPUT]\n{runtime_input}"
        )
        result = self._call_json(prompt)
        if result:
            try:
                parsed = CreateProofTypeSkillDecision.model_validate(result)
                if parsed.proof_type_name:
                    parsed.proof_type_name = parsed.proof_type_name.strip()
                return parsed
            except Exception:
                pass
        return self._fallback_create_proof_type_skill(current_state, user_message)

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

    def _call_json(self, prompt: str, enable_thinking: bool = False) -> dict | None:
        if not settings.deepseek_api_key:
            logger.warning("ai call skipped because deepseek api key missing")
            return None
        payload = {
            "model": settings.deepseek_model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "你必须只输出可解析 JSON，不允许输出额外文本。"},
                {"role": "user", "content": prompt},
            ],
        }
        if enable_thinking:
            payload["thinking"] = {"type": "enabled"}
        last_error: Exception | None = None
        timeout = httpx.Timeout(float(settings.deepseek_timeout_seconds), connect=20.0)
        headers = {
            "Authorization": f"Bearer {settings.deepseek_api_key}",
            "Content-Type": "application/json",
        }
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                with httpx.Client(timeout=timeout) as client:
                    response = client.post(
                        f"{settings.deepseek_api_base}/chat/completions",
                        headers=headers,
                        json=payload,
                    )
                    if response.status_code in self.RETRYABLE_STATUS_CODES:
                        raise httpx.HTTPStatusError(
                            f"retryable deepseek status={response.status_code}",
                            request=response.request,
                            response=response,
                        )
                    response.raise_for_status()
                    data = response.json()
                    content = data["choices"][0]["message"]["content"]
                    return json.loads(content)
            except (httpx.TransportError, httpx.TimeoutException, httpx.HTTPStatusError) as exc:
                last_error = exc
                if attempt >= self.MAX_RETRIES or not self._should_retry_ai_error(exc):
                    break
                logger.warning("ai call retrying attempt=%s error=%r", attempt, exc)
                time.sleep(0.8 * attempt)
            except (KeyError, IndexError, json.JSONDecodeError) as exc:
                logger.warning("ai call parse failed error=%r", exc)
                return None
        logger.warning("ai call failed after retries error=%r", last_error)
        return None

    def _should_retry_ai_error(self, exc: Exception) -> bool:
        if isinstance(exc, (httpx.TransportError, httpx.TimeoutException)):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in self.RETRYABLE_STATUS_CODES
        return False

    def _fallback_create_proof_type_skill(self, current_state: str, user_message: str) -> CreateProofTypeSkillDecision:
        proof_type_name = self._fallback_extract_proof_type_name(user_message)
        if proof_type_name:
            return CreateProofTypeSkillDecision(
                recognized=True,
                proof_type_name=proof_type_name,
                next_action="show_confirm_card",
                reply="我识别到你要创建的证明类型名称了，请确认。",
            )
        if current_state == "WAITING_NAME":
            return CreateProofTypeSkillDecision(
                recognized=False,
                proof_type_name=None,
                next_action="ask_name",
                reply="我还没识别出你要创建的证明类型名称。请直接回复名称，比如：在职证明",
            )
        return CreateProofTypeSkillDecision(
            recognized=False,
            proof_type_name=None,
            next_action="ask_name",
            reply="请问需要创建的证明类型的名字是什么？",
        )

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
        elif "薪资" in message or "收入" in message:
            proof_type_name = "薪资证明"
        elif "入职" in message:
            proof_type_name = "入职证明"
        return {"proof_type_name": proof_type_name, "target_employee_name": None, "fields": {}}

    def _fallback_extract_proof_type_name(self, message: str) -> str | None:
        normalized = (message or "").strip()
        patterns = [
            r"^(新增|创建|添加|新建|增加)证明类型\s*(?:叫|名称是)?\s*(.+)$",
            r"^(新增|创建|添加|新建|增加)\s*(.+?)\s*证明类型$",
            r"^证明类型(?:叫|名称是)?\s*(.+)$",
            r"^我要创建的证明类型(?:叫|名称是)?\s*(.+)$",
            r"^(.+?证明)$",
            r"^(在职证明|离职证明|薪资证明|收入证明|入职证明|工作证明|实习证明)$",
        ]
        blacklist = {"你猜是啥", "你猜", "随便", "不知道", "证明类型", "创建证明类型", "新增证明类型", "帮我想一个"}
        for pattern in patterns:
            match = re.match(pattern, normalized)
            if match:
                candidate = match.group(match.lastindex or 1).strip()
                if candidate and candidate not in blacklist:
                    return candidate
        return None

    def _fallback_select_proof_type_and_template(self, message: str, proof_catalog: list[dict[str, Any]]) -> AIProofSelectionResult:
        normalized_message = (message or "").strip()
        selected_type_name: str | None = None
        selected_template_name: str | None = None

        for item in proof_catalog:
            proof_type_name = str(item.get("proof_type_name") or "").strip()
            if proof_type_name and proof_type_name in normalized_message:
                selected_type_name = proof_type_name
                break

        if not selected_type_name:
            inferred_type_name = self._fallback_extract(message).get("proof_type_name")
            if inferred_type_name:
                for item in proof_catalog:
                    proof_type_name = str(item.get("proof_type_name") or "").strip()
                    if proof_type_name == inferred_type_name:
                        selected_type_name = proof_type_name
                        break

        matched_catalog_item: dict[str, Any] | None = None
        for item in proof_catalog:
            if str(item.get("proof_type_name") or "").strip() == (selected_type_name or ""):
                matched_catalog_item = item
                break

        candidate_templates = list((matched_catalog_item or {}).get("templates") or [])
        for template in candidate_templates:
            template_name = str(template.get("name") or "").strip()
            if template_name and template_name in normalized_message:
                selected_template_name = template_name
                break

        if not selected_template_name and len(candidate_templates) == 1:
            selected_template_name = str(candidate_templates[0].get("name") or "").strip() or None

        confidence = 0.0
        if selected_type_name and selected_template_name:
            confidence = 0.9
        elif selected_type_name:
            confidence = 0.6

        return AIProofSelectionResult(
            proof_type_name=selected_type_name,
            template_name=selected_template_name,
            confidence=confidence,
            reason="fallback_match",
        )

