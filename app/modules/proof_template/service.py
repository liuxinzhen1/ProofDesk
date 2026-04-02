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
        if not self.proof_type_repository.get_by_id(dto.proof_type_id):
            raise BizException("绑定的证明类型不存在", error_code="PROOF_TYPE_NOT_FOUND")
        if not file.filename or not file.filename.lower().endswith(".docx"):
            raise BizException("仅支持上传 .docx 模板", error_code="TEMPLATE_FILE_INVALID")

        code = self._generate_code(dto.proof_type_id, dto.name)
        target = settings.template_storage_path / f"{code}.docx"
        with target.open("wb") as output:
            shutil.copyfileobj(file.file, output)

        entity = ProofTemplate(
            code=code,
            name=dto.name.strip(),
            proof_type_id=dto.proof_type_id,
            status=dto.status,
            original_file_path=str(target),
        )
        entity = self.repository.save(entity)
        fields = self.document_service.scan_template_fields(Path(entity.original_file_path))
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
