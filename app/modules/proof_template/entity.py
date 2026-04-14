from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import TimestampMixin


class ProofTemplate(Base, TimestampMixin):
    __tablename__ = "proof_template"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    proof_type_id: Mapped[int] = mapped_column(ForeignKey("proof_type.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ENABLED")
    original_file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    processed_file_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    preview_images_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")


class ProofTemplateField(Base, TimestampMixin):
    __tablename__ = "proof_template_field"
    __table_args__ = (UniqueConstraint("template_id", "field_name", name="uk_template_field"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("proof_template.id"), nullable=False)
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
