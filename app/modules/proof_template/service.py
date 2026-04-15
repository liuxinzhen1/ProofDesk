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
        if not file.filename or Path(file.filename).suffix.lower() != ".docx":
            raise BizException("仅支持上传 .docx 模板", error_code="TEMPLATE_FILE_INVALID")

        temp_path = settings.template_storage_path / f"_upload_{dto.proof_type_id}_{file.filename}"
        temp_path.parent.mkdir(parents=True, exist_ok=True)
        with temp_path.open("wb") as output:
            shutil.copyfileobj(file.file, output)
        return self.create_from_local_file(dto, temp_path)

    def create_from_local_file(
        self,
        dto: ProofTemplateCreateDTO,
        source_path: Path,
        detected_fields: list[str] | None = None,
        preview_image_paths: list[str] | None = None,
        processed_file_path: str | None = None,
    ) -> ProofTemplateVO:
        if not self.proof_type_repository.get_by_id(dto.proof_type_id):
            raise BizException("绑定的证明类型不存在", error_code="PROOF_TYPE_NOT_FOUND")
        source_path = Path(source_path)
        source_suffix = source_path.suffix.lower()
        if source_suffix != ".docx":
            raise BizException("仅支持上传 .docx 模板", error_code="TEMPLATE_FILE_INVALID")

        normalized_name = dto.name.strip()
        if self.repository.get_by_name_and_type(normalized_name, dto.proof_type_id):
            raise BizException("同一证明类型下模板名称不能重复", error_code="TEMPLATE_NAME_DUPLICATE")

        code = self._generate_code(dto.proof_type_id, dto.name)
        target = settings.template_storage_path / f"{code}{source_suffix}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, target)

        normalized_preview_paths = self._normalize_preview_images(preview_image_paths, code=code)
        entity = ProofTemplate(
            code=code,
            name=normalized_name,
            proof_type_id=dto.proof_type_id,
            status=dto.status,
            original_file_path=str(target),
            processed_file_path=processed_file_path or str(target),
            preview_images_json=self.repository.dump_preview_images(normalized_preview_paths),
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

    def list_enabled_by_proof_type(self, proof_type_id: int) -> list[ProofTemplateVO]:
        return [self._to_vo(item) for item in self.repository.list_by_proof_type(proof_type_id)]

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

    def get_processed_file_path(self, entity_id: int) -> Path:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        path = Path(entity.processed_file_path or entity.original_file_path)
        if not path.exists():
            raise BizException("模板文件不存在，请重新上传模板", error_code="TEMPLATE_FILE_MISSING")
        return path

    def ensure_preview_images(self, entity_id: int) -> list[str]:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")

        preview_paths = [path for path in self.repository.load_preview_images(entity) if Path(path).exists()]
        if preview_paths:
            return preview_paths

        preview_dir = settings.template_storage_path / "_query_preview"
        fields = self.repository.get_fields(entity.id)
        if not fields:
            fields = self.document_service.scan_template_fields(Path(entity.original_file_path))
            self.repository.replace_fields(entity.id, fields)
        try:
            generated = self.document_service.render_template_preview_images(
                Path(entity.original_file_path),
                preview_dir,
                entity.code,
                title=entity.name,
                fields=fields,
                field_occurrence_map=self.document_service.count_template_field_occurrences(Path(entity.original_file_path), fields),
                fallback_template_path=Path(entity.original_file_path),
                max_pages=10,
            )
        except Exception:
            return []
        preview_paths = [str(path) for path in generated]
        entity.preview_images_json = self.repository.dump_preview_images(preview_paths)
        self.repository.save(entity)
        return preview_paths

    def get_preview_images(self, entity_id: int) -> list[str]:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")
        return [path for path in self.repository.load_preview_images(entity) if Path(path).exists()]

    def ensure_cover_preview_image(self, entity_id: int) -> list[str]:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("模板不存在", 404, "TEMPLATE_NOT_FOUND")

        preview_paths = [path for path in self.repository.load_preview_images(entity) if Path(path).exists()]
        if preview_paths:
            return preview_paths

        preview_dir = settings.template_storage_path / "_query_preview"
        fields = self.repository.get_fields(entity.id)
        if not fields:
            fields = self.document_service.scan_template_fields(Path(entity.original_file_path))
            self.repository.replace_fields(entity.id, fields)

        output_path = preview_dir / f"{entity.code}_1.png"
        try:
            generated = self.document_service.render_template_preview_image(
                Path(entity.original_file_path),
                output_path,
                title=entity.name,
                fields=fields,
                field_occurrence_map=self.document_service.count_template_field_occurrences(Path(entity.original_file_path), fields),
                fallback_template_path=Path(entity.original_file_path),
            )
        except Exception:
            return []

        preview_paths = [str(generated)] if generated and Path(generated).exists() else []
        entity.preview_images_json = self.repository.dump_preview_images(preview_paths)
        self.repository.save(entity)
        return preview_paths

    def _to_vo(self, entity: ProofTemplate) -> ProofTemplateVO:
        return ProofTemplateVO.model_validate(entity).model_copy(
            update={
                "fields": self.repository.get_fields(entity.id),
                "preview_image_paths": self.repository.load_preview_images(entity),
            }
        )

    @staticmethod
    def _generate_code(proof_type_id: int, name: str) -> str:
        return f"TPL{proof_type_id}{abs(hash(name.strip())) % 100000:05d}"

    def _normalize_preview_images(self, preview_image_paths: list[str] | None, code: str) -> list[str]:
        if not preview_image_paths:
            return []
        preview_dir = settings.template_storage_path / "_saved_preview"
        preview_dir.mkdir(parents=True, exist_ok=True)
        normalized: list[str] = []
        for index, source in enumerate(preview_image_paths, start=1):
            source_path = Path(source)
            if not source_path.exists():
                continue
            target = preview_dir / f"{code}_{index}{source_path.suffix.lower() or '.png'}"
            shutil.copyfile(source_path, target)
            normalized.append(str(target))
        return normalized
