from typing import Any

from pydantic import BaseModel, Field

from app.modules.common.schemas import ORMModel


class CreateApplicationRequest(BaseModel):
    applicant_user_id: str
    message: str


class UpdateApplicationDataRequest(BaseModel):
    fields: dict[str, Any]


class TemplateSelectRequest(BaseModel):
    template_id: int


class ProofTypeSelectRequest(BaseModel):
    proof_type_id: int


class ProofApplicationQueryDTO(BaseModel):
    applicant_user_id: str | None = None
    status: str | None = None


class ProofApplicationVO(ORMModel):
    id: int
    application_no: str
    applicant_user_id: str
    target_employee_name: str | None
    proof_type_id: int | None
    template_id: int | None
    status: str
    collected_data: str
    missing_fields: str
    document_name: str | None
    generated_word_path: str | None
    generated_pdf_path: str | None
    generated_zip_path: str | None


class ProofApplicationLogVO(ORMModel):
    action: str
    detail: str
    created_at: Any


class ProofApplicationDetailVO(ProofApplicationVO):
    logs: list[ProofApplicationLogVO] = Field(default_factory=list)
