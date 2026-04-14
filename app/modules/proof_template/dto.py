from pydantic import BaseModel, Field

from app.modules.common.schemas import ORMModel


class ProofTemplateCreateDTO(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    proof_type_id: int
    status: str = "ENABLED"


class ProofTemplateUpdateDTO(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    status: str = "ENABLED"


class ProofTemplateQueryDTO(BaseModel):
    page: int = 1
    page_size: int = 10
    proof_type_id: int | None = None
    status: str | None = None
    name: str | None = None


class ProofTemplateStatusDTO(BaseModel):
    status: str = Field(pattern="^(ENABLED|DISABLED)$")


class ProofTemplateVO(ORMModel):
    id: int
    code: str
    name: str
    proof_type_id: int
    status: str
    original_file_path: str
    processed_file_path: str | None = None
    preview_image_paths: list[str] = []
    fields: list[str] = []
