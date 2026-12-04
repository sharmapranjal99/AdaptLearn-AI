"""Domain exceptions and consistent JSON error responses."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pymongo.errors import ConnectionFailure
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("app.errors")


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_failed"


class LLMUnavailableError(AppError):
    """Raised when Groq is not configured, unreachable, or returns unusable output.

    The API surfaces this as 503 so the UI can show a meaningful message instead of
    silently falling back to fabricated AI content.
    """

    status_code = 503
    code = "ai_unavailable"


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"


def _body(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message, exc.details))

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content=_body("http_error", str(exc.detail)),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errors = []
        for e in exc.errors():
            if e.get("type") == "json_invalid":
                # loc is (body, <char offset>) here; a field name would be misleading.
                errors.append({"field": "", "message": "Request body is not valid JSON"})
            else:
                errors.append({"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]})
        return JSONResponse(status_code=422, content=_body("validation_failed", "Invalid request", {"errors": errors}))

    @app.exception_handler(ConnectionFailure)
    async def _db_unavailable(_: Request, exc: ConnectionFailure):
        # Covers ServerSelectionTimeoutError / AutoReconnect / NetworkTimeout: MongoDB is down or unreachable.
        log.error("Database unavailable: %s", exc)
        return JSONResponse(
            status_code=503,
            content=_body("database_unavailable",
                          "The database is unavailable. Check that MongoDB is running and MONGODB_URI in backend/.env is correct."),
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        log.exception("Unhandled error: %s", exc)
        return JSONResponse(status_code=500, content=_body("internal_error", "An unexpected error occurred"))
