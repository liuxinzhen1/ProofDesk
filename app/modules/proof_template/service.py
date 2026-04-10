import shutil
from pathlib import Path

from fastapi import UploadFile

from app.core.config import settings
from app.core.exception import BizException
from app.modules.common.schemas import PageResult
from app.modules.document.service import DocumentService
from app.modules.proof_template.dto import ProofTemplateCreateDTO, ProofTemplateQueryDTO, ProofTemplateUpdateDTO, ProofTemplateVO
from app.modules.proof_template.entity import ProofTemplate
from app.modules.proof_template.repository import ProofTemplateRepository
from app.modules.proof_type.repository import ProofTypeRepository


class ProofTemplateService:
    def __init__(self, repository: ProofTemplateRepository, proof_type_repository: ProofTypeRepository, document_service: DocumentService):
        self.repository = repository
        self.proof_type_repository = proof_type_repository
        self.document_service = document_service

    def create(self, dto: ProofTemplateCreateDTO, file: UploadFile) -> ProofTemplateVO:
        if not file.filename or Path(file.filename).suffix.lower() not in {".doc", ".docx"}:
            raise BizException("仅支持上传 .doc 或 .docx 模板", error_code="TEMPLATE_FILE_INVALID")

        temp_path = settings.template_storage_path / f"_upload_{dto.proof_type_id}_{file.filename}"
        temp_path.parent.mkdir(parents=True, exist_ok=True)
        with temp_path.open("wb") as output:
            shutil.copyfileobj(file.file, output)
        return self.create_from_local_file(dto, temp_path)

    def create_from_local_file(self, dto: ProofTemplateCreateDTO, source_path: Path, detected_fields: list[str] | None = None) -> ProofTemplateVO:
        if not self.proof_type_repository.get_by_id(dto.proof_type_id):
            raise BizException("绑定的证明类型不存在", error_code="PROOF_TYPE_NOT_FOUND")
        source_path = Path(source_path)
        source_suffix = source_path.suffix.lower()
        if source_suffix not in {".doc", ".docx"}:
            raise BizException("仅支持上传 .doc 或 .docx 模板", error_code="TEMPLATE_FILE_INVALID")

        normalized_name = dto.name.strip()
        if self.repository.get_by_name_and_type(normalized_name, dto.proof_type_id):
            raise BizException("同一证明类型下模板名称不能重复", error_code="TEMPLATE_NAME_DUPLICATE")

        code = self._generate_code(dto.proof_type_id, dto.name)
        target = settings.template_storage_path / f"{code}{source_suffix}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, target)

        entity = ProofTemplate(
            code=code,
            name=normalized_name,
            proof_type_id=dto.proof_type_id,
            status=dto.status,
            original_file_path=str(target),
        )
        entity = self.repository.save(entity)
        fields = detected_fields if detected_fields is not None else self.document_service.scan_template_fields(Path(entity.original_file_path))
        self.repository.replace_fields(entity.id, fields)
        return self._to_vo(entity)

    def update(self, entity_id: int, dto: ProofTemplateUpdateDTO) -> ProofTemplateVO:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        entity.name = dto.name.strip()
        entity.status = dto.status
        entity = self.repository.save(entity)
        return self._to_vo(entity)

    def toggle_status(self, entity_id: int, status: str) -> ProofTemplateVO:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        entity.status = status
        entity = self.repository.save(entity)
        return self._to_vo(entity)

    def list_page(self, query: ProofTemplateQueryDTO) -> PageResult[ProofTemplateVO]:
        items, total = self.repository.list_page(query.page, query.page_size, query.proof_type_id, query.status, query.name)
        return PageResult.of([self._to_vo(item) for item in items], query.page, query.page_size, total)

    def get(self, entity_id: int) -> ProofTemplateVO:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        return self._to_vo(entity)

    def scan_fields(self, entity_id: int) -> list[str]:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        fields = self.document_service.scan_template_fields(Path(entity.original_file_path))
        self.repository.replace_fields(entity.id, fields)
        return fields

    def _to_vo(self, entity: ProofTemplate) -> ProofTemplateVO:
        return ProofTemplateVO.model_validate(entity).model_copy(update={"fields": self.repository.get_fields(entity.id)})

    @staticmethod
    def _generate_code(proof_type_id: int, name: str) -> str:
        return f"TPL{proof_type_id}{abs(hash(name.strip())) % 100000:05d}"
