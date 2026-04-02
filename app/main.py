from fastapi import FastAPI

from app import models  # noqa: F401
from app.api.router import api_router
from app.core.database import Base, engine
from app.core.exception import register_exception_handlers
from app.core.storage import ensure_storage_dirs
from app.modules.feishu.long_connection import long_connection_runner


def create_app() -> FastAPI:
    app = FastAPI(title="ProofDesk", version="0.1.0")
    Base.metadata.create_all(bind=engine)
    ensure_storage_dirs()
    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api/v1")

    @app.on_event("startup")
    def on_startup() -> None:
        long_connection_runner.start()

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "long_connection": True}

    return app


app = create_app()
