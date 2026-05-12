from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.modules.proof_batch.entity import ProofBatch, ProofBatchItem


class ProofBatchRepository:
    def __init__(self, db: Session):
        self.db = db

    def save_batch(self, batch: ProofBatch) -> ProofBatch:
        self.db.add(batch)
        self.db.commit()
        self.db.refresh(batch)
        return batch

    def save_item(self, item: ProofBatchItem) -> ProofBatchItem:
        self.db.add(item)
        self.db.commit()
        self.db.refresh(item)
        return item

    def get_batch(self, batch_id: int) -> ProofBatch | None:
        return self.db.get(ProofBatch, batch_id)

    def get_item(self, item_id: int) -> ProofBatchItem | None:
        return self.db.get(ProofBatchItem, item_id)

    def list_items(self, batch_id: int) -> list[ProofBatchItem]:
        stmt = select(ProofBatchItem).where(ProofBatchItem.batch_id == batch_id).order_by(ProofBatchItem.row_no.asc(), ProofBatchItem.id.asc())
        return list(self.db.scalars(stmt).all())

    def list_by_user(self, applicant_user_id: str) -> list[ProofBatch]:
        stmt = select(ProofBatch).where(ProofBatch.applicant_user_id == applicant_user_id).order_by(desc(ProofBatch.id))
        return list(self.db.scalars(stmt).all())

    def replace_items(self, batch_id: int, items: list[ProofBatchItem]) -> list[ProofBatchItem]:
        for existing in self.list_items(batch_id):
            self.db.delete(existing)
        self.db.commit()
        saved: list[ProofBatchItem] = []
        for item in items:
            self.db.add(item)
            saved.append(item)
        self.db.commit()
        for item in saved:
            self.db.refresh(item)
        return saved
