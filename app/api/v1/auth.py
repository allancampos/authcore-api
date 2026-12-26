from http import HTTPStatus

from fastapi import APIRouter, BackgroundTasks, Depends, Response

from app.api.dependencies import AuthServiceDep, EmailSenderDep, RateLimiterDep, limit_by_ip
from app.api.errors import document_errors
from app.core.email import EmailSender, deliver
from app.core.rate_limit import (
    FORGOT_PASSWORD_PER_ACCOUNT,
    FORGOT_PASSWORD_PER_IP,
    LOGIN_PER_ACCOUNT,
    LOGIN_PER_IP,
    REGISTER_PER_ACCOUNT,
    REGISTER_PER_IP,
    TOKEN_PER_IP,
)
from app.core.security import hash_token
from app.models.user import normalize_email
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RefreshTokenRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenPairResponse,
    VerifyEmailRequest,
)
from app.services.auth_service import AuthService

router = APIRouter(
    prefix="/auth",
    tags=["authentication"],
    responses=document_errors(HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.TOO_MANY_REQUESTS),
)

NO_STORE = {"Cache-Control": "no-store"}  # tokens must not end up in any cache


def account_key(email: str) -> str:
    """Name an account in Redis without storing the address there."""
    return hash_token(normalize_email(email))


@router.post(
    "/register",
    status_code=HTTPStatus.ACCEPTED,
    summary="Create an account",
    dependencies=[Depends(limit_by_ip(REGISTER_PER_IP))],
)
async def register(
    body: RegisterRequest,
    auth_service: AuthServiceDep,
    rate_limiter: RateLimiterDep,
    email_sender: EmailSenderDep,
    background_tasks: BackgroundTasks,
) -> MessageResponse:
    """The reply is the same whether or not the address already has an account."""
    await rate_limiter.check(REGISTER_PER_ACCOUNT, account_key(body.email))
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
    dependencies=[Depends(limit_by_ip(TOKEN_PER_IP))],
)
async def verify_email(body: VerifyEmailRequest, auth_service: AuthServiceDep) -> None:
    await auth_service.verify_email(body.token)


@router.post(
    "/login",
    summary="Log in",
    responses=document_errors(HTTPStatus.UNAUTHORIZED),
    dependencies=[Depends(limit_by_ip(LOGIN_PER_IP))],
)
async def login(
    body: LoginRequest,
    auth_service: AuthServiceDep,
    rate_limiter: RateLimiterDep,
    response: Response,
) -> TokenPairResponse:
    await rate_limiter.check(LOGIN_PER_ACCOUNT, account_key(body.email))
    tokens = await auth_service.login(email=body.email, password=body.password.get_secret_value())
    response.headers.update(NO_STORE)
    return TokenPairResponse.model_validate(tokens)


@router.post(
    "/refresh",
    summary="Exchange a refresh token for new tokens",
    responses=document_errors(HTTPStatus.UNAUTHORIZED),
    dependencies=[Depends(limit_by_ip(TOKEN_PER_IP))],
)
async def refresh(
    body: RefreshTokenRequest, auth_service: AuthServiceDep, response: Response
) -> TokenPairResponse:
    """Each refresh token works once. Using one again ends the whole session."""
    tokens = await auth_service.refresh(body.refresh_token)
    response.headers.update(NO_STORE)
    return TokenPairResponse.model_validate(tokens)


@router.post(
    "/logout",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Log out",
    dependencies=[Depends(limit_by_ip(TOKEN_PER_IP))],
)
async def logout(body: RefreshTokenRequest, auth_service: AuthServiceDep) -> None:
    """Works even when the access token has expired. The access token stops working at once."""
    await auth_service.logout(body.refresh_token)


@router.post(
    "/forgot-password",
    status_code=HTTPStatus.ACCEPTED,
    summary="Ask for a password reset email",
    dependencies=[Depends(limit_by_ip(FORGOT_PASSWORD_PER_IP))],
)
async def forgot_password(
    body: ForgotPasswordRequest,
    auth_service: AuthServiceDep,
    rate_limiter: RateLimiterDep,
    email_sender: EmailSenderDep,
    background_tasks: BackgroundTasks,
) -> MessageResponse:
    """The reply is the same whether or not the address has an account."""
    await rate_limiter.check(FORGOT_PASSWORD_PER_ACCOUNT, account_key(body.email))
    # Even looking up the account waits until the response is out. A known address takes
    # longer to handle than an unknown one, and the response time would give that away.
    background_tasks.add_task(send_reset_email, auth_service, email_sender, body.email)
    return MessageResponse(message="If the address has an account, an email is on its way.")


async def send_reset_email(auth_service: AuthService, sender: EmailSender, address: str) -> None:
    email = await auth_service.forgot_password(address)
    if email is not None:
        await deliver(sender, email)


@router.post(
    "/reset-password",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Set a new password",
    responses=document_errors(HTTPStatus.BAD_REQUEST),
    dependencies=[Depends(limit_by_ip(TOKEN_PER_IP))],
)
async def reset_password(
    body: ResetPasswordRequest,
    auth_service: AuthServiceDep,
    email_sender: EmailSenderDep,
    background_tasks: BackgroundTasks,
) -> None:
    """Logs out every device."""
    email = await auth_service.reset_password(
        token=body.token, new_password=body.new_password.get_secret_value()
    )
    background_tasks.add_task(deliver, email_sender, email)
