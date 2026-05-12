import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.exception import BizException
from app.modules.ai.service import AIService
from app.modules.document.service import DocumentService
from app.modules.proof_application.repository import ProofApplicationRepository
from app.modules.proof_batch.dto import BatchCreateRequest, BatchDetailVO, BatchParseTextRequest, BatchVO
from app.modules.proof_batch.repository import ProofBatchRepository
from app.modules.proof_batch.service import ProofBatchService
from app.modules.proof_template.repository import ProofTemplateRepository
from app.modules.proof_type.repository import ProofTypeRepository

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> ProofBatchService:
    return ProofBatchService(
        db,
        ProofBatchRepository(db),
        ProofApplicationRepository(db),
        ProofTypeRepository(db),
        ProofTemplateRepository(db),
        AIService(),
        DocumentService(),
    )


@router.post("/parse-text", response_model=BatchDetailVO)
def parse_text(dto: BatchParseTextRequest, service: ProofBatchService = Depends(get_service)) -> BatchDetailVO:
    batch = service.create_draft(dto.applicant_user_id)
    if dto.proof_type_id:
        batch = service.set_proof_type(batch.id, dto.proof_type_id)
    batch = service.set_template(batch.id, dto.template_id)
    batch = service.parse_text(batch.id, dto.text)
    return service.get(batch.id)


@router.post("", response_model=BatchDetailVO)
def create(dto: BatchCreateRequest, service: ProofBatchService = Depends(get_service)) -> BatchDetailVO:
    batch = service.create_draft(dto.applicant_user_id)
    if dto.proof_type_id:
        batch = service.set_proof_type(batch.id, dto.proof_type_id)
    batch = service.set_template(batch.id, dto.template_id)
    batch = service.replace_records(batch.id, dto.records)
    return service.get(batch.id)


@router.post("/{batch_id}/import-excel", response_model=BatchDetailVO)
def import_excel(batch_id: int, file: UploadFile = File(...), service: ProofBatchService = Depends(get_service)) -> BatchDetailVO:
    if not file.filename or Path(file.filename).suffix.lower() != ".xlsx":
        raise BizException("请上传 .xlsx 文件", error_code="BATCH_EXCEL_INVALID")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp:
        tmp.write(file.file.read())
        tmp_path = Path(tmp.name)
    batch = service.import_excel(batch_id, tmp_path)
    try:
        tmp_path.unlink(missing_ok=True)
    except Exception:
        pass
    return service.get(batch.id)


@router.post("/{batch_id}/confirm", response_model=BatchVO)
def confirm(batch_id: int, service: ProofBatchService = Depends(get_service)) -> BatchVO:
    batch = service.confirm_generate(batch_id)
    threading.Thread(target=_run_batch_generation, args=(batch.id,), daemon=True).start()
    return BatchVO.model_validate(batch)


@router.get("/{batch_id}", response_model=BatchDetailVO)
def get(batch_id: int, service: ProofBatchService = Depends(get_service)) -> BatchDetailVO:
    return service.get(batch_id)


@router.get("/{batch_id}/excel")
def download_excel(batch_id: int, service: ProofBatchService = Depends(get_service)) -> FileResponse:
    path = service.export_excel(batch_id)
    return FileResponse(path, filename=path.name)


@router.get("/{batch_id}/download")
def download_result(batch_id: int, service: ProofBatchService = Depends(get_service)) -> FileResponse:
    detail = service.get(batch_id)
    if not detail.result_zip_path or not Path(detail.result_zip_path).exists():
        raise BizException("批量结果文件尚未生成", error_code="BATCH_RESULT_NOT_READY")
    path = Path(detail.result_zip_path)
    return FileResponse(path, filename=path.name)


def _run_batch_generation(batch_id: int) -> None:
    db = SessionLocal()
    try:
        service = ProofBatchService(
            db,
            ProofBatchRepository(db),
            ProofApplicationRepository(db),
            ProofTypeRepository(db),
            ProofTemplateRepository(db),
            AIService(),
            DocumentService(),
        )
        service.run_generation(batch_id)
    finally:
        db.close()
