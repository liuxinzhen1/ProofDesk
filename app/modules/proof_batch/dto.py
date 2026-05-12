from typing import Any

from pydantic import BaseModel, Field

from app.modules.common.schemas import ORMModel


class BatchParseTextRequest(BaseModel):
    applicant_user_id: str
    proof_type_id: int | None = None
    template_id: int
    text: str


class BatchRecordInput(BaseModel):
    row_no: int | None = None
    row_key: str | None = None
    document_name: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class BatchCreateRequest(BaseModel):
    applicant_user_id: str
    proof_type_id: int | None = None
    template_id: int
    records: list[BatchRecordInput]


class BatchItemVO(ORMModel):
    id: int
    batch_id: int
    row_no: int
    row_key: str
    document_name: str | None
    status: str
    data_json: str
    missing_fields_json: str
    error_message: str | None
    application_id: int | None
    generated_word_path: str | None
    generated_pdf_path: str | None
    generated_zip_path: str | None


class BatchVO(ORMModel):
    id: int
    batch_no: str
    applicant_user_id: str
    proof_type_id: int | None
    template_id: int | None
    status: str
    source_type: str | None
    source_text: str | None
    ocr_text: str | None
    total_count: int
    success_count: int
    failed_count: int
    result_zip_path: str | None
    result_excel_path: str | None
    failed_excel_path: str | None


class BatchDetailVO(BatchVO):
    items: list[BatchItemVO] = Field(default_factory=list)
