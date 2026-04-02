from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class BizException(Exception):
    def __init__(self, message: str, status_code: int = 400, error_code: str = "BIZ_ERROR"):
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        super().__init__(message)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(BizException)
    async def handle_biz_exception(_: Request, exc: BizException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"success": False, "error_code": exc.error_code, "message": exc.message},
        )

    @app.exception_handler(Exception)
    async def handle_exception(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"success": False, "error_code": "INTERNAL_ERROR", "message": f"系统异常: {exc}"},
        )
