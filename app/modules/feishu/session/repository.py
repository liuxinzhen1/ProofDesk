import json

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.modules.feishu.session.entity import FeishuSession


class FeishuSessionRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_active(self, open_id: str, chat_id: str) -> FeishuSession | None:
        stmt = select(FeishuSession).where(FeishuSession.status != "DONE")
        if open_id:
            stmt = stmt.where(or_(FeishuSession.open_id == open_id, FeishuSession.chat_id == chat_id))
        else:
            stmt = stmt.where(FeishuSession.chat_id == chat_id)
        stmt = stmt.order_by(FeishuSession.id.desc())
        return self.db.scalar(stmt)

    def get_active_by_open_id(self, open_id: str) -> FeishuSession | None:
        stmt = (
            select(FeishuSession)
            .where(FeishuSession.open_id == open_id)
            .where(FeishuSession.status != "DONE")
            .order_by(FeishuSession.id.desc())
        )
        return self.db.scalar(stmt)

    def get_by_id(self, session_id: int) -> FeishuSession | None:
        return self.db.get(FeishuSession, session_id)

    def save(self, entity: FeishuSession) -> FeishuSession:
        self.db.add(entity)
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def finish(self, entity: FeishuSession) -> FeishuSession:
        entity.status = "DONE"
        self.db.add(entity)
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def clear_active(self, open_id: str, chat_id: str) -> None:
        stmt = delete(FeishuSession).where(FeishuSession.status != "DONE")
        if open_id:
            stmt = stmt.where(or_(FeishuSession.open_id == open_id, FeishuSession.chat_id == chat_id))
        else:
            stmt = stmt.where(FeishuSession.chat_id == chat_id)
        self.db.execute(stmt)
        self.db.commit()

    def clear_active_by_open_id(self, open_id: str) -> None:
        self.db.execute(delete(FeishuSession).where(FeishuSession.open_id == open_id).where(FeishuSession.status != "DONE"))
        self.db.commit()

    @staticmethod
    def load_context(entity: FeishuSession) -> dict:
        try:
            return json.loads(entity.context_json or "{}")
        except json.JSONDecodeError:
            return {}

    @staticmethod
    def dump_context(context: dict) -> str:
        return json.dumps(context or {}, ensure_ascii=False)
