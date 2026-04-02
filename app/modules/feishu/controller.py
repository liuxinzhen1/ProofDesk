from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.feishu.service import FeishuService

router = APIRouter()


def get_service(db: Session = Depends(get_db)) -> FeishuService:
    return FeishuService(db)


@router.post("/events")
async def receive_events(request: Request, service: FeishuService = Depends(get_service)) -> dict:
    payload = await request.json()
    return service.handle_event(payload)


@router.post("/card-actions")
async def card_actions(request: Request, service: FeishuService = Depends(get_service)) -> dict:
    payload = await request.json()
    return service.handle_card_action(payload)
