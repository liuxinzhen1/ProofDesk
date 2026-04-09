import uuid

from app.core.exception import BizException
from app.modules.common.schemas import PageResult
from app.modules.proof_type.dto import ProofTypeCreateDTO, ProofTypeQueryDTO, ProofTypeUpdateDTO, ProofTypeVO
from app.modules.proof_type.entity import ProofType
from app.modules.proof_type.repository import ProofTypeRepository
from sqlalchemy.exc import IntegrityError


class ProofTypeService:
    def __init__(self, repository: ProofTypeRepository):
        self.repository = repository

    def create(self, dto: ProofTypeCreateDTO) -> ProofTypeVO:
        name = dto.name.strip()
        if self.repository.get_by_name(name):
            raise BizException("证明类型名称已存在", error_code="PROOF_TYPE_NAME_DUPLICATE")

        last_exc: IntegrityError | None = None
        for _ in range(5):
            code = self._generate_code(name)
            if self.repository.get_by_code(code):
                continue
            entity = ProofType(code=code, name=name, status=dto.status)
            try:
                return ProofTypeVO.model_validate(self.repository.save(entity))
            except IntegrityError as exc:
                self.repository.db.rollback()
                message = str(exc).lower()
                if "proof_type.name" in message:
                    raise BizException("证明类型名称已存在", error_code="PROOF_TYPE_NAME_DUPLICATE") from exc
                if "proof_type.code" in message:
                    last_exc = exc
                    continue
                raise BizException("创建证明类型失败，请稍后重试", error_code="PROOF_TYPE_CREATE_FAILED") from exc

        raise BizException("证明类型编码冲突，请重试", error_code="PROOF_TYPE_CODE_CONFLICT") from last_exc

    def update(self, entity_id: int, dto: ProofTypeUpdateDTO) -> ProofTypeVO:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("证明类型不存在", 404, "PROOF_TYPE_NOT_FOUND")
        name = dto.name.strip()
        duplicate = self.repository.get_by_name(name)
        if duplicate and duplicate.id != entity_id:
            raise BizException("证明类型名称已存在", error_code="PROOF_TYPE_NAME_DUPLICATE")
        entity.name = name
        entity.status = dto.status
        return ProofTypeVO.model_validate(self.repository.save(entity))

    def list_page(self, query: ProofTypeQueryDTO) -> PageResult[ProofTypeVO]:
        items, total = self.repository.list_page(query.name, query.status, query.page, query.page_size)
        return PageResult.of([ProofTypeVO.model_validate(item) for item in items], query.page, query.page_size, total)

    def toggle_status(self, entity_id: int, status: str) -> ProofTypeVO:
        entity = self.repository.get_by_id(entity_id)
        if not entity:
            raise BizException("证明类型不存在", 404, "PROOF_TYPE_NOT_FOUND")
        entity.status = status
        return ProofTypeVO.model_validate(self.repository.save(entity))

    def list_enabled(self) -> list[ProofTypeVO]:
        return [ProofTypeVO.model_validate(item) for item in self.repository.list_enabled()]

    @staticmethod
    def _generate_code(_: str) -> str:
        return f"PT{uuid.uuid4().hex[:12].upper()}"
