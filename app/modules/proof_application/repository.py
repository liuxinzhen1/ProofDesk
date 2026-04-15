from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session

from app.modules.proof_application.entity import EmployeeProfile, ProofApplication, ProofApplicationLog, ProofApplicationStatus


ACTIVE_APPLICATION_STATUSES = [
    ProofApplicationStatus.INIT.value,
    ProofApplicationStatus.WAITING_TEMPLATE_SELECT.value,
    ProofApplicationStatus.WAITING_INFO_FILL.value,
    ProofApplicationStatus.WAITING_CONFIRM.value,
    ProofApplicationStatus.GENERATING.value,
]


class ProofApplicationRepository:
    def __init__(self, db: Session):
        self.db = db
        self._ensure_schema()

    def save(self, entity: ProofApplication) -> ProofApplication:
        self.db.add(entity)
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def save_log(self, log: ProofApplicationLog) -> None:
        self.db.add(log)
        self.db.commit()

    def get_by_id(self, entity_id: int) -> ProofApplication | None:
        return self.db.get(ProofApplication, entity_id)

    def get_active_by_user(self, applicant_user_id: str) -> ProofApplication | None:
        stmt = (
            select(ProofApplication)
            .where(ProofApplication.applicant_user_id == applicant_user_id, ProofApplication.status.in_(ACTIVE_APPLICATION_STATUSES))
            .order_by(desc(ProofApplication.id))
        )
        return self.db.scalar(stmt)

    def list_by_user(self, applicant_user_id: str, status: str | None) -> list[ProofApplication]:
        stmt = select(ProofApplication).where(ProofApplication.applicant_user_id == applicant_user_id)
        if status:
            stmt = stmt.where(ProofApplication.status == status)
        stmt = stmt.order_by(desc(ProofApplication.id))
        return list(self.db.scalars(stmt).all())

    def list_logs(self, application_id: int) -> list[ProofApplicationLog]:
        stmt = select(ProofApplicationLog).where(ProofApplicationLog.application_id == application_id).order_by(ProofApplicationLog.id.asc())
        return list(self.db.scalars(stmt).all())

    def get_employee_profile(self, user_id: str) -> EmployeeProfile | None:
        return self.db.scalar(select(EmployeeProfile).where(EmployeeProfile.user_id == user_id))

    def _ensure_schema(self) -> None:
        rows = self.db.execute(text("PRAGMA table_info(proof_application)")).fetchall()
        columns = {row[1] for row in rows}
        if "document_name" in columns:
            return
        self.db.execute(text("ALTER TABLE proof_application ADD COLUMN document_name VARCHAR(150)"))
        self.db.commit()
