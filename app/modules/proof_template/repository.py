from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.modules.proof_template.entity import ProofTemplate, ProofTemplateField


class ProofTemplateRepository:
    def __init__(self, db: Session):
        self.db = db

    def save(self, entity: ProofTemplate) -> ProofTemplate:
        self.db.add(entity)
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def get_by_id(self, entity_id: int) -> ProofTemplate | None:
        return self.db.get(ProofTemplate, entity_id)

    def get_by_name_and_type(self, name: str, proof_type_id: int) -> ProofTemplate | None:
        stmt = select(ProofTemplate).where(
            ProofTemplate.name == name,
            ProofTemplate.proof_type_id == proof_type_id,
        )
        return self.db.scalar(stmt)

    def list_by_proof_type(self, proof_type_id: int) -> list[ProofTemplate]:
        stmt = select(ProofTemplate).where(ProofTemplate.proof_type_id == proof_type_id, ProofTemplate.status == "ENABLED").order_by(ProofTemplate.id.desc())
        return list(self.db.scalars(stmt).all())

    def list_page(self, page: int, page_size: int, proof_type_id: int | None, status: str | None, name: str | None) -> tuple[list[ProofTemplate], int]:
        stmt = select(ProofTemplate)
        count_stmt = select(func.count(ProofTemplate.id))
        if proof_type_id:
            stmt = stmt.where(ProofTemplate.proof_type_id == proof_type_id)
            count_stmt = count_stmt.where(ProofTemplate.proof_type_id == proof_type_id)
        if status:
            stmt = stmt.where(ProofTemplate.status == status)
            count_stmt = count_stmt.where(ProofTemplate.status == status)
        if name:
            stmt = stmt.where(ProofTemplate.name.like(f"%{name}%"))
            count_stmt = count_stmt.where(ProofTemplate.name.like(f"%{name}%"))
        stmt = stmt.order_by(ProofTemplate.id.desc()).offset((page - 1) * page_size).limit(page_size)
        return list(self.db.scalars(stmt).all()), self.db.scalar(count_stmt) or 0

    def replace_fields(self, template_id: int, field_names: list[str]) -> None:
        self.db.execute(delete(ProofTemplateField).where(ProofTemplateField.template_id == template_id))
        self.db.add_all([ProofTemplateField(template_id=template_id, field_name=name) for name in field_names])
        self.db.commit()

    def get_fields(self, template_id: int) -> list[str]:
        stmt = select(ProofTemplateField.field_name).where(ProofTemplateField.template_id == template_id).order_by(ProofTemplateField.field_name.asc())
        return list(self.db.scalars(stmt).all())
