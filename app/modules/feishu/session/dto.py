from pydantic import BaseModel


class ProofTypeNameExtractionResult(BaseModel):
    proof_type_name: str | None = None


class CreateProofTypeSkillDecision(BaseModel):
    recognized: bool = False
    proof_type_name: str | None = None
    next_action: str = "ask_name"
    reply: str = "请问需要创建的证明类型名称是什么？"
