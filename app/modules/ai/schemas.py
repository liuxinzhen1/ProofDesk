from typing import Any

from pydantic import BaseModel, Field


class AIIntentResult(BaseModel):
    intent: str = Field(default="UNKNOWN")
    confidence: float = Field(default=0.0)
    reason: str | None = None


class AIExtractionResult(BaseModel):
    proof_type_name: str | None = None
    target_employee_name: str | None = None
    fields: dict[str, Any] = Field(default_factory=dict)

