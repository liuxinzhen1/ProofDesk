from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.common.schemas import PageResult
from app.modules.proof_type.dto import ProofTypeCreateDTO, ProofTypeQueryDTO, ProofTypeStatusDTO, ProofTypeUpdateDTO, ProofTypeVO
from app.modules.proof_type.repository import ProofTypeRepository
from app.modules.proof_type.service import ProofTypeService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> ProofTypeService:
    return ProofTypeService(ProofTypeRepository(db))


@router.post("", response_model=ProofTypeVO)
def create(dto: ProofTypeCreateDTO, service: ProofTypeService = Depends(get_service)) -> ProofTypeVO:
    return service.create(dto)


@router.put("/{entity_id}", response_model=ProofTypeVO)
def update(entity_id: int, dto: ProofTypeUpdateDTO, service: ProofTypeService = Depends(get_service)) -> ProofTypeVO:
    return service.update(entity_id, dto)


@router.get("", response_model=PageResult[ProofTypeVO])
def list_page(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    name: str | None = None,
    status: str | None = None,
    service: ProofTypeService = Depends(get_service),
) -> PageResult[ProofTypeVO]:
    return service.list_page(ProofTypeQueryDTO(page=page, page_size=page_size, name=name, status=status))


@router.patch("/{entity_id}/status", response_model=ProofTypeVO)
def toggle_status(entity_id: int, dto: ProofTypeStatusDTO, service: ProofTypeService = Depends(get_service)) -> ProofTypeVO:
    return service.toggle_status(entity_id, dto.status)


@router.get("/enabled/options", response_model=list[ProofTypeVO])
def list_enabled(service: ProofTypeService = Depends(get_service)) -> list[ProofTypeVO]:
    return service.list_enabled()
