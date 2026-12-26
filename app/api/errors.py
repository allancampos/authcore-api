"""One error format for the whole API: Problem Details (RFC 9457) plus a stable `code`."""

from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app.core.exceptions import (
    AppError,
    EmailNotVerifiedError,
    InvalidCredentialsError,
    InvalidOneTimeTokenError,
    InvalidRefreshTokenError,
    NotAuthenticatedError,
    OwnRoleChangeError,
    PermissionDeniedError,
    TooManyRequestsError,
    UserNotFoundError,
    WrongPasswordError,
)

# Clients compare `code`, so we spell the values out. Python's own names are not stable:
# HTTPStatus(422).name is UNPROCESSABLE_ENTITY in 3.12 and UNPROCESSABLE_CONTENT in 3.13+.
CODES = {
    HTTPStatus.BAD_REQUEST: "bad_request",  # the body could not even be read as text
    HTTPStatus.NOT_FOUND: "not_found",
    HTTPStatus.METHOD_NOT_ALLOWED: "method_not_allowed",
    HTTPStatus.SERVICE_UNAVAILABLE: "service_unavailable",
}

# HTTP requires this header on every 401. It tells the client how to authenticate.
BEARER = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class ErrorResponse:
    status: HTTPStatus
    code: str
    detail: str
    headers: Mapping[str, str] | None = None


# The one place where business errors meet HTTP.
APP_ERRORS: dict[type[AppError], ErrorResponse] = {
    InvalidCredentialsError: ErrorResponse(
        HTTPStatus.UNAUTHORIZED,
        "invalid_credentials",
        "The email or password is wrong, or the email is not verified yet.",
        BEARER,
    ),
    NotAuthenticatedError: ErrorResponse(
        HTTPStatus.UNAUTHORIZED, "not_authenticated", "Sign in to continue.", BEARER
    ),
    InvalidRefreshTokenError: ErrorResponse(
        HTTPStatus.UNAUTHORIZED, "invalid_refresh_token", "Log in again to continue.", BEARER
    ),
    TooManyRequestsError: ErrorResponse(
        HTTPStatus.TOO_MANY_REQUESTS, "too_many_requests", "Wait a moment, then try again."
    ),
    InvalidOneTimeTokenError: ErrorResponse(
        HTTPStatus.BAD_REQUEST,
        "invalid_token",
        "This token is not valid. It may have expired or already been used.",
    ),
    # Not 401: the access token is fine, so the client should not try to refresh it.
    WrongPasswordError: ErrorResponse(
        HTTPStatus.BAD_REQUEST, "wrong_password", "The current password is wrong."
    ),
    PermissionDeniedError: ErrorResponse(
        HTTPStatus.FORBIDDEN, "permission_denied", "Your account may not do this."
    ),
    UserNotFoundError: ErrorResponse(
        HTTPStatus.NOT_FOUND, "user_not_found", "There is no user with this id."
    ),
    OwnRoleChangeError: ErrorResponse(
        HTTPStatus.CONFLICT, "own_role_change", "Another admin has to change your role."
    ),
    EmailNotVerifiedError: ErrorResponse(
        HTTPStatus.CONFLICT, "email_not_verified", "This user has not verified their email yet."
    ),
}


class FieldError(BaseModel):
    field: str
    message: str


class ProblemDetails(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str | None = None
    errors: list[FieldError] | None = None


def document_errors(*statuses: HTTPStatus) -> dict[int | str, dict[str, Any]]:
    """Describe a route's error responses in the Swagger documentation."""
    content: dict[str, Any] = {"application/problem+json": {}}
    return {int(status): {"model": ProblemDetails, "content": content} for status in statuses}


def problem_response(
    status: int,
    code: str,
    *,
    detail: str | None = None,
    errors: list[FieldError] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    problem = ProblemDetails(
        title=HTTPStatus(status).phrase,
        status=status,
        code=code,
        detail=detail,
        errors=errors,
    )
    return JSONResponse(
        problem.model_dump(exclude_none=True),
        status_code=status,
        headers=headers,
        media_type="application/problem+json",
    )


async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
    error = APP_ERRORS[type(exc)]
    headers = error.headers
    if isinstance(exc, TooManyRequestsError):
        headers = {"Retry-After": str(exc.retry_after)}
    return problem_response(error.status, error.code, detail=error.detail, headers=headers)


async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
    code = CODES.get(HTTPStatus(exc.status_code), f"http_{exc.status_code}")
    return problem_response(exc.status_code, code, detail=exc.detail, headers=exc.headers)


async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default handler also returns the rejected `input`, which could be a password.
    errors = [
        FieldError(field=".".join(str(part) for part in error["loc"]), message=error["msg"])
        for error in exc.errors()
    ]
    return problem_response(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "validation_error",
        detail="The request is not valid.",
        errors=errors,
    )


async def handle_unexpected_error(_request: Request, _exc: Exception) -> JSONResponse:
    # The client learns nothing about the cause. Starlette re-raises the exception after
    # this response is sent, so the server log still gets the full traceback.
    return problem_response(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error")


def register_error_handlers(app: FastAPI) -> None:
    app.exception_handler(AppError)(handle_app_error)
    app.exception_handler(HTTPException)(handle_http_exception)
    app.exception_handler(RequestValidationError)(handle_validation_error)
    app.exception_handler(Exception)(handle_unexpected_error)
