from pydantic import BaseModel

from app.modules.common.schemas import ORMModel


class FeishuCommandResult(ORMModel):
    handled: bool
    reply_type: str
    content: str | dict
