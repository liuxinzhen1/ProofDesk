from enum import StrEnum

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import TimestampMixin


class ProofBatchStatus(StrEnum):
    DRAFT = "DRAFT"
    READY = "READY"
    GENERATING = "GENERATING"
    COMPLETED = "COMPLETED"
    PARTIAL_FAILED = "PARTIAL_FAILED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ProofBatchItemStatus(StrEnum):
    READY = "READY"
    MISSING = "MISSING"
    GENERATING = "GENERATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class ProofBatch(Base, TimestampMixin):
    __tablename__ = "proof_batch"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    batch_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    applicant_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    proof_type_id: Mapped[int | None] = mapped_column(ForeignKey("proof_type.id"), nullable=True)
    template_id: Mapped[int | None] = mapped_column(ForeignKey("proof_template.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=ProofBatchStatus.DRAFT.value)
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    success_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    result_zip_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    result_excel_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failed_excel_path: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ProofBatchItem(Base, TimestampMixin):
    __tablename__ = "proof_batch_item"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("proof_batch.id"), nullable=False)
    row_no: Mapped[int] = mapped_column(Integer, nullable=False)
    row_key: Mapped[str] = mapped_column(String(64), nullable=False)
    document_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=ProofBatchItemStatus.MISSING.value)
    data_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    missing_fields_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("proof_application.id"), nullable=True)
    generated_word_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    generated_pdf_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    generated_zip_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
