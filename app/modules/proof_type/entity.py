from enum import StrEnum

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import TimestampMixin


class StatusEnum(StrEnum):
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"


class ProofType(Base, TimestampMixin):
    __tablename__ = "proof_type"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=StatusEnum.ENABLED.value, nullable=False)
