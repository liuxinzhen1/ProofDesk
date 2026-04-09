from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.modules.proof_type.entity import ProofType


class ProofTypeRepository:
    def __init__(self, db: Session):
        self.db = db

    def save(self, entity: ProofType) -> ProofType:
        self.db.add(entity)
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def get_by_id(self, entity_id: int) -> ProofType | None:
        return self.db.get(ProofType, entity_id)

    def get_by_name(self, name: str) -> ProofType | None:
        return self.db.scalar(select(ProofType).where(ProofType.name == name))

    def get_by_code(self, code: str) -> ProofType | None:
        return self.db.scalar(select(ProofType).where(ProofType.code == code))

    def list_page(self, name: str | None, status: str | None, page: int, page_size: int) -> tuple[list[ProofType], int]:
        stmt: Select[tuple[ProofType]] = select(ProofType)
        count_stmt = select(func.count(ProofType.id))
        if name:
            stmt = stmt.where(ProofType.name.like(f"%{name}%"))
            count_stmt = count_stmt.where(ProofType.name.like(f"%{name}%"))
        if status:
            stmt = stmt.where(ProofType.status == status)
            count_stmt = count_stmt.where(ProofType.status == status)
        stmt = stmt.order_by(ProofType.id.desc()).offset((page - 1) * page_size).limit(page_size)
        return list(self.db.scalars(stmt).all()), self.db.scalar(count_stmt) or 0

    def list_enabled(self) -> list[ProofType]:
        return list(self.db.scalars(select(ProofType).where(ProofType.status == "ENABLED").order_by(ProofType.id.desc())).all())
