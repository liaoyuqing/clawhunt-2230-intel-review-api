from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Domain error rendered as a stable JSON envelope.

    Codes used by this service:
      409 -> unfinished_items | lock_held | lock_expired | lock_required |
             invalid_state | already_submitted | already_removed |
             check_item_superseded | tag_not_found
      422 -> validation_error (field level, with errors[])
      404 -> not_found (cross org and missing rows are indistinguishable)
      403 -> forbidden_role
      401 -> unauthenticated
    """

    def __init__(self, status_code: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra or {}

    def payload(self) -> dict:
        body = {"code": self.code, "message": self.message}
        body.update(self.extra)
        return body


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.payload())

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path", "header")]
            errors.append({"field": ".".join(loc) or "body", "message": str(err.get("msg", "invalid value"))})
        return JSONResponse(
            status_code=422,
            content={"code": "validation_error", "message": "request validation failed", "errors": errors},
        )
