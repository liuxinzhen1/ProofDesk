from enum import StrEnum

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import TimestampMixin


class ProofApplicationStatus(StrEnum):
    INIT = "INIT"
    WAITING_TEMPLATE_SELECT = "WAITING_TEMPLATE_SELECT"
    WAITING_INFO_FILL = "WAITING_INFO_FILL"
    WAITING_CONFIRM = "WAITING_CONFIRM"
    GENERATING = "GENERATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ProofApplication(Base, TimestampMixin):
    __tablename__ = "proof_application"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    application_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    applicant_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_employee_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    proof_type_id: Mapped[int | None] = mapped_column(ForeignKey("proof_type.id"), nullable=True)
    template_id: Mapped[int | None] = mapped_column(ForeignKey("proof_template.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    collected_data: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    missing_fields: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    document_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    generated_word_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    generated_pdf_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    generated_zip_path: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ProofApplicationLog(Base, TimestampMixin):
    __tablename__ = "proof_application_log"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("proof_application.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)


class CompanySubject(Base, TimestampMixin):
    __tablename__ = "company_subject"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ENABLED", nullable=False)


class EmployeeProfile(Base, TimestampMixin):
    __tablename__ = "employee_profile"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    employee_name: Mapped[str] = mapped_column(String(100), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    entry_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    leave_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    position: Mapped[str | None] = mapped_column(String(100), nullable=True)
    salary_amount: Mapped[str | None] = mapped_column(String(100), nullable=True)
