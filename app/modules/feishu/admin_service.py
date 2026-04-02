import re

from app.modules.proof_type.service import ProofTypeService


class FeishuAdminService:
    def __init__(self, proof_type_service: ProofTypeService):
        self.proof_type_service = proof_type_service

    def try_handle(self, message: str) -> dict | None:
        normalized = (message or '').strip()
        if not normalized:
            return None

        list_match = re.match(r'^(查看|列出)(证明类型)$', normalized)
        if list_match:
            items = self.proof_type_service.list_enabled()
            if not items:
                return {
                    'reply_type': 'text',
                    'content': '当前还没有任何证明类型。你可以发送：新增证明类型 在职证明'
                }
            lines = [f'- {item.name}（{item.code}）' for item in items]
            return {
                'reply_type': 'text',
                'content': '当前已启用的证明类型：\n' + '\n'.join(lines)
            }

        return None
