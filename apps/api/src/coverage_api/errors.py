"""JSON errors: `{"error": {"code": ..., "message": ..., "details": ...}}`.

Messages follow the DESIGN voice: plain, neutral, and they name the step that
failed. They never echo file contents, tokens or personal data.
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from coverage_core.coverage import MixedSourcesError
from coverage_core.errors import (
    ContainerRejected,
    MutationError,
    MutationNotApplicable,
    SigningError,
    TurtleSyntaxError,
)
from coverage_db.credentials import CredentialError, CredentialProblem
from coverage_db.operations import OperationError, RunStateError
from coverage_db.quotas import QuotaExceeded, QuotaKind
from coverage_db.runs import ImportFailed
from coverage_db.storage import StorageError

logger = logging.getLogger("coverage_api.errors")

MIB = 1024 * 1024


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ApiError(Exception):
    """An error with a status, a stable code and a message for the user."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, details=details))
    return JSONResponse(body.model_dump(), status_code=status_code, headers=headers)


def not_found(thing: str) -> ApiError:
    return ApiError(404, "not_found", f"{thing} not found.")


def format_mib(size: int) -> str:
    return f"{size / MIB:.1f} MB"


_HTTP_CODES = {
    400: ("bad_request", "The request could not be read."),
    404: ("not_found", "Not found."),
    405: ("method_not_allowed", "This method is not allowed here."),
    413: ("request_too_large", "Upload failed: the request body is larger than allowed."),
    415: ("unsupported_media_type", "The request body type is not accepted here."),
}


_CREDENTIAL_MESSAGES: dict[CredentialProblem, str] = {
    CredentialProblem.USERNAME_INVALID: (
        "A username has 3 to 32 characters from a-z, 0-9, _ and -, "
        "and starts with a letter or digit."
    ),
    CredentialProblem.USERNAME_RESERVED: "This username is reserved. Choose another.",
    CredentialProblem.PASSWORD_TOO_SHORT: "The password is too short: use at least 10 characters.",
    CredentialProblem.PASSWORD_TOO_LONG: "The password is too long: use at most 128 characters.",
    CredentialProblem.PASSWORD_MATCHES_USERNAME: (
        "The password must not be the same as the username."
    ),
    CredentialProblem.DISPLAY_NAME_INVALID: (
        "Use at most 64 visible characters for the display name, or leave it empty."
    ),
}


def _quota_message(error: QuotaExceeded) -> str:
    if error.kind is QuotaKind.STORAGE:
        remaining = max(0, error.limit - error.used)
        return (
            f"Storage quota reached: this needs {format_mib(error.requested)} and "
            f"{format_mib(remaining)} of {format_mib(error.limit)} remain. "
            "Delete containers to free space."
        )
    return (
        f"Run quota reached: {error.used} of {error.limit} runs started today (UTC); "
        f"this needs {error.requested} more."
    )


def install_handlers(app: FastAPI) -> None:
    """Map every error the API raises, or lets core raise, to the JSON error shape."""

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, error: ApiError) -> JSONResponse:
        return error_response(
            error.status_code, error.code, error.message, error.details, error.headers
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        code, message = _HTTP_CODES.get(error.status_code, ("http_error", "The request failed."))
        headers = dict(error.headers) if error.headers else None
        return error_response(error.status_code, code, message, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
        details = [
            {"location": [str(part) for part in item.get("loc", ())], "message": item.get("msg")}
            for item in error.errors()
        ]
        return error_response(
            422, "invalid_request", "Request check failed: a field is missing or invalid.", details
        )

    @app.exception_handler(ContainerRejected)
    async def _rejected(request: Request, error: ContainerRejected) -> JSONResponse:
        return error_response(
            422,
            "container_rejected",
            f"Reading the container failed: {error.detail}.",
            {"reason": error.reason.value},
        )

    @app.exception_handler(MutationNotApplicable)
    async def _not_applicable(request: Request, error: MutationNotApplicable) -> JSONResponse:
        return error_response(409, "mutation_not_applicable", f"Mutation not applicable: {error}.")

    @app.exception_handler(MutationError)
    async def _mutation_error(request: Request, error: MutationError) -> JSONResponse:
        return error_response(422, "mutation_invalid", f"Preparing the mutation failed: {error}.")

    @app.exception_handler(TurtleSyntaxError)
    async def _turtle_error(request: Request, error: TurtleSyntaxError) -> JSONResponse:
        return error_response(
            422,
            "turtle_invalid",
            f"Reading the Turtle member failed: {error}.",
            {"line": error.line, "column": error.column},
        )

    @app.exception_handler(SigningError)
    async def _signing_error(request: Request, error: SigningError) -> JSONResponse:
        return error_response(
            422, "signing_material_invalid", f"Loading the signing material failed: {error}."
        )

    @app.exception_handler(MixedSourcesError)
    async def _mixed_sources(request: Request, error: MixedSourcesError) -> JSONResponse:
        return error_response(409, "mixed_sources", f"Building the matrix failed: {error}.")

    @app.exception_handler(QuotaExceeded)
    async def _quota_error(request: Request, error: QuotaExceeded) -> JSONResponse:
        return error_response(
            409,
            "quota_exceeded",
            _quota_message(error),
            {
                "kind": error.kind.value,
                "limit": error.limit,
                "used": error.used,
                "requested": error.requested,
            },
        )

    @app.exception_handler(RunStateError)
    async def _run_state(request: Request, error: RunStateError) -> JSONResponse:
        return error_response(409, "run_state", str(error))

    @app.exception_handler(CredentialError)
    async def _credential_error(request: Request, error: CredentialError) -> JSONResponse:
        return error_response(422, error.problem.value, _CREDENTIAL_MESSAGES[error.problem])

    @app.exception_handler(OperationError)
    async def _operation_error(request: Request, error: OperationError) -> JSONResponse:
        return error_response(422, "invalid_request", str(error))

    @app.exception_handler(ImportFailed)
    async def _import_failed(request: Request, error: ImportFailed) -> JSONResponse:
        details = [{"index": problem.index, "reason": problem.reason} for problem in error.problems]
        return error_response(
            422,
            "import_rejected",
            "Importing the manifests failed: at least one manifest was rejected; nothing was "
            "stored.",
            details,
        )

    @app.exception_handler(StorageError)
    async def _storage_error(request: Request, error: StorageError) -> JSONResponse:
        logger.error("storage_error", extra={"event": "storage_error"})
        return error_response(
            500, "storage_error", "Reading or writing a stored file failed. Try again later."
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, error: Exception) -> JSONResponse:
        logger.error(
            "unhandled_error",
            extra={"event": "unhandled_error", "error_type": type(error).__name__},
        )
        return error_response(500, "internal_error", "The server failed to complete the request.")


COMMON_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Sign-in required"},
    403: {"model": ErrorResponse, "description": "Request check failed or access denied"},
    404: {"model": ErrorResponse, "description": "Not found, or not visible to this account"},
    422: {"model": ErrorResponse, "description": "Invalid request"},
    429: {"model": ErrorResponse, "description": "Rate limit reached"},
}
"""Error responses documented on every route."""
