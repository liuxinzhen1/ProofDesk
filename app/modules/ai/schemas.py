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


class AITemplateFillResult(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    question: str | None = None
    document_name: str | None = None


class AIProofSelectionResult(BaseModel):
    proof_type_name: str | None = None
    template_name: str | None = None
    confidence: float = Field(default=0.0)
    reason: str | None = None

