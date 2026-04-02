from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.ai.service import AIService
from app.modules.document.service import DocumentService
from app.modules.proof_application.dto import CreateApplicationRequest, ProofApplicationDetailVO, ProofApplicationVO, ProofTypeSelectRequest, TemplateSelectRequest, UpdateApplicationDataRequest
from app.modules.proof_application.repository import ProofApplicationRepository
from app.modules.proof_application.service import ProofApplicationService
from app.modules.proof_template.repository import ProofTemplateRepository
from app.modules.proof_type.repository import ProofTypeRepository

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> ProofApplicationService:
    return ProofApplicationService(
        ProofApplicationRepository(db),
        ProofTypeRepository(db),
        ProofTemplateRepository(db),
        AIService(),
        DocumentService(),
    )


@router.post("/conversation")
def conversation(dto: CreateApplicationRequest, service: ProofApplicationService = Depends(get_service)) -> dict:
    return service.start_or_continue(dto.applicant_user_id, dto.message)


@router.post("/{application_id}/select-proof-type")
def select_proof_type(application_id: int, dto: ProofTypeSelectRequest, service: ProofApplicationService = Depends(get_service)) -> dict:
    return service.select_proof_type(application_id, dto.proof_type_id)


@router.post("/{application_id}/select-template")
def select_template(application_id: int, dto: TemplateSelectRequest, service: ProofApplicationService = Depends(get_service)) -> dict:
    return service.select_template(application_id, dto.template_id)


@router.post("/{application_id}/fields")
def fill_fields(application_id: int, dto: UpdateApplicationDataRequest, service: ProofApplicationService = Depends(get_service)) -> dict:
    return service.fill_fields(application_id, dto.fields)


@router.post("/{application_id}/confirm", response_model=ProofApplicationVO)
def confirm_generate(application_id: int, service: ProofApplicationService = Depends(get_service)) -> ProofApplicationVO:
    return service.confirm_generate(application_id)


@router.get("/{application_id}", response_model=ProofApplicationDetailVO)
def get(application_id: int, service: ProofApplicationService = Depends(get_service)) -> ProofApplicationDetailVO:
    return service.get(application_id)


@router.get("", response_model=list[ProofApplicationVO])
def list_by_user(
    applicant_user_id: str = Query(...),
    status: str | None = None,
    service: ProofApplicationService = Depends(get_service),
) -> list[ProofApplicationVO]:
    return service.list_by_user(applicant_user_id, status)
