from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.common.schemas import PageResult
from app.modules.document.service import DocumentService
from app.modules.proof_template.dto import ProofTemplateCreateDTO, ProofTemplateQueryDTO, ProofTemplateStatusDTO, ProofTemplateUpdateDTO, ProofTemplateVO
from app.modules.proof_template.repository import ProofTemplateRepository
from app.modules.proof_template.service import ProofTemplateService
from app.modules.proof_type.repository import ProofTypeRepository

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> ProofTemplateService:
    return ProofTemplateService(ProofTemplateRepository(db), ProofTypeRepository(db), DocumentService())


@router.post("", response_model=ProofTemplateVO)
def create(
    name: str = Form(...),
    proof_type_id: int = Form(...),
    status: str = Form("ENABLED"),
    file: UploadFile = File(...),
    service: ProofTemplateService = Depends(get_service),
) -> ProofTemplateVO:
    return service.create(ProofTemplateCreateDTO(name=name, proof_type_id=proof_type_id, status=status), file)


@router.put("/{entity_id}", response_model=ProofTemplateVO)
def update(entity_id: int, dto: ProofTemplateUpdateDTO, service: ProofTemplateService = Depends(get_service)) -> ProofTemplateVO:
    return service.update(entity_id, dto)


@router.patch("/{entity_id}/status", response_model=ProofTemplateVO)
def toggle_status(entity_id: int, dto: ProofTemplateStatusDTO, service: ProofTemplateService = Depends(get_service)) -> ProofTemplateVO:
    return service.toggle_status(entity_id, dto.status)


@router.get("", response_model=PageResult[ProofTemplateVO])
def list_page(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    proof_type_id: int | None = None,
    status: str | None = None,
    name: str | None = None,
    service: ProofTemplateService = Depends(get_service),
) -> PageResult[ProofTemplateVO]:
    return service.list_page(ProofTemplateQueryDTO(page=page, page_size=page_size, proof_type_id=proof_type_id, status=status, name=name))


@router.get("/{entity_id}", response_model=ProofTemplateVO)
def get(entity_id: int, service: ProofTemplateService = Depends(get_service)) -> ProofTemplateVO:
    return service.get(entity_id)


@router.post("/{entity_id}/scan-fields")
def scan_fields(entity_id: int, service: ProofTemplateService = Depends(get_service)) -> dict:
    return {"fields": service.scan_fields(entity_id)}
