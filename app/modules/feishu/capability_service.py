class FeishuCapabilityService:
    def route(self, capability: str, message: str) -> dict:
        normalized = (message or "").strip()

        if capability == "create_proof_type":
            if normalized and any(keyword in normalized for keyword in ["新增证明类型", "创建证明类型", "添加证明类型", "新建证明类型", "增加证明类型"]):
                return {"action": "delegate_create_proof_type"}
            return {
                "action": "reply_text",
                "result": {
                    "reply_type": "text",
                    "content": "你可以这样创建证明类型：新增证明类型 在职证明",
                },
            }

        if capability == "create_proof_template":
            return {
                "action": "reply_text",
                "result": {
                    "reply_type": "text",
                    "content": "你现在要的是“创建证明模板”。这一层入口已经接好了，下一步我会按你的要求单独收敛模板创建流程。",
                },
            }

        if capability == "query_proof_template":
            return {
                "action": "reply_text",
                "result": {
                    "reply_type": "text",
                    "content": "你现在要的是“查询证明模板”。这一层入口已经接好了，下一步我会按你的要求单独收敛模板查询流程。",
                },
            }

        if capability == "generate_proof":
            return {"action": "delegate_generate_proof"}

        return {
            "action": "reply_card",
            "result": {
                "reply_type": "card",
                "content": None,
            },
        }
