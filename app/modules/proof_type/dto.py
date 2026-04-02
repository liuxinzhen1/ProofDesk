from pydantic import BaseModel, Field

from app.modules.common.schemas import ORMModel
from app.modules.proof_type.entity import StatusEnum


class ProofTypeCreateDTO(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    status: str = StatusEnum.ENABLED.value


class ProofTypeUpdateDTO(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    status: str = StatusEnum.ENABLED.value


class ProofTypeQueryDTO(BaseModel):
    page: int = 1
    page_size: int = 10
    name: str | None = None
    status: str | None = None


class ProofTypeStatusDTO(BaseModel):
    status: str = Field(pattern="^(ENABLED|DISABLED)$")


class ProofTypeVO(ORMModel):
    id: int
    code: str
    name: str
    status: str
