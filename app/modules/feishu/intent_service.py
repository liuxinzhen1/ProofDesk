from dataclasses import dataclass


@dataclass
class CapabilityIntent:
    capability: str
    confidence: str


class FeishuIntentService:
    _KEYWORDS: dict[str, list[str]] = {
        "create_proof_type": [
            "新增证明类型",
            "创建证明类型",
            "添加证明类型",
            "新建证明类型",
            "增加证明类型",
        ],
        "create_proof_template": [
            "新增证明模板",
            "创建证明模板",
            "添加证明模板",
            "新建证明模板",
            "上传证明模板",
            "上传模板",
        ],
        "query_proof_template": [
            "查看证明模板",
            "查询证明模板",
            "列出证明模板",
            "证明模板列表",
            "模板列表",
            "查看模板",
            "查询模板",
        ],
        "generate_proof": [
            "开证明",
            "生成证明",
            "我要开",
            "帮我开",
            "帮我生成",
            "开一个",
            "开一份",
            "生成一份",
            "在职证明",
            "离职证明",
            "薪资证明",
            "入职证明",
        ],
        "batch_generate_proof": [
            "批量生成证明",
            "批量开证明",
            "批量证明",
            "多份证明",
            "一批证明",
        ],
    }

    def detect_capability(self, message: str) -> CapabilityIntent:
        normalized = (message or "").strip()
        if not normalized:
            return CapabilityIntent(capability="unknown", confidence="low")

        if any(keyword in normalized for keyword in self._KEYWORDS.get("batch_generate_proof", [])):
            return CapabilityIntent(capability="batch_generate_proof", confidence="high")

        for capability, keywords in self._KEYWORDS.items():
            if any(keyword in normalized for keyword in keywords):
                return CapabilityIntent(capability=capability, confidence="high")

        return CapabilityIntent(capability="unknown", confidence="low")
