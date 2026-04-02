from app.core.exception import BizException
from app.modules.common.schemas import PageResult
from app.modules.proof_type.dto import ProofTypeCreateDTO, ProofTypeQueryDTO, ProofTypeUpdateDTO, ProofTypeVO
from app.modules.proof_type.entity import ProofType
from app.modules.proof_type.repository import ProofTypeRepository


class ProofTypeService:
    def __init__(self, repository: ProofTypeRepository):
        self.repository = repository

    def create(self, dto: ProofTypeCreateDTO) -> ProofTypeVO:
        name = dto.name.strip()
        if self.repository.get_by_name(name):
            raise BizException("证明类型名称已存在", error_code="PROOF_TYPE_NAME_DUPLICATE")
        code = self._generate_code(name)
        entity = ProofType(code=code, name=name, status=dto.status)
        return ProofTypeVO.model_validate(self.repository.save(entity))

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
    def _generate_code(name: str) -> str:
        return f"PT{name.encode('utf-8').hex()[:12].upper()}"
