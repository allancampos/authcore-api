from http import HTTPStatus

from fastapi import APIRouter, BackgroundTasks, Response

from app.api.dependencies import AuthServiceDep, EmailSenderDep
from app.api.errors import document_errors
from app.core.email import deliver
from app.schemas.auth import (
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    TokenPairResponse,
    VerifyEmailRequest,
)

router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
    responses=document_errors(HTTPStatus.UNPROCESSABLE_ENTITY),
)


@router.post("/register", status_code=HTTPStatus.ACCEPTED, summary="Create an account")
async def register(
    body: RegisterRequest,
    auth_service: AuthServiceDep,
    email_sender: EmailSenderDep,
    background_tasks: BackgroundTasks,
) -> MessageResponse:
    """The reply is the same whether or not the address already has an account."""
    email = await auth_service.register(
        email=body.email, password=body.password.get_secret_value(), full_name=body.full_name
    )
    # Sent after the response, so a slow mail server does not keep the client waiting.
    background_tasks.add_task(deliver, email_sender, email)
    return MessageResponse(message="Check your inbox to finish signing up.")


@router.post(
    "/verify-email",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Confirm an email address",
    responses=document_errors(HTTPStatus.BAD_REQUEST),
)
async def verify_email(body: VerifyEmailRequest, auth_service: AuthServiceDep) -> None:
    await auth_service.verify_email(body.token)


@router.post("/login", summary="Log in", responses=document_errors(HTTPStatus.UNAUTHORIZED))
async def login(
    body: LoginRequest, auth_service: AuthServiceDep, response: Response
) -> TokenPairResponse:
    tokens = await auth_service.login(email=body.email, password=body.password.get_secret_value())
    response.headers["Cache-Control"] = "no-store"  # tokens must not end up in any cache
    return TokenPairResponse.model_validate(tokens)
