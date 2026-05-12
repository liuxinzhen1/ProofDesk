from fastapi import APIRouter

from app.modules.feishu.controller import router as feishu_router
from app.modules.proof_application.controller import router as proof_application_router
from app.modules.proof_batch.controller import router as proof_batch_router
from app.modules.proof_template.controller import router as proof_template_router
from app.modules.proof_type.controller import router as proof_type_router

api_router = APIRouter()
api_router.include_router(proof_type_router, prefix="/proof-types", tags=["Proof Types"])
api_router.include_router(proof_template_router, prefix="/proof-templates", tags=["Proof Templates"])
api_router.include_router(proof_application_router, prefix="/proof-applications", tags=["Proof Applications"])
api_router.include_router(proof_batch_router, prefix="/proof-batches", tags=["Proof Batches"])
api_router.include_router(feishu_router, prefix="/feishu", tags=["Feishu"])
