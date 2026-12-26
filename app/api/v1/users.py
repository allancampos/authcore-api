from http import HTTPStatus

from fastapi import APIRouter, BackgroundTasks

from app.api.dependencies import CurrentUserDep, EmailSenderDep, RateLimiterDep, UserServiceDep
from app.api.errors import document_errors
from app.core.email import deliver
from app.core.rate_limit import PASSWORD_CHECK_PER_ACCOUNT
from app.schemas.user import (
    ChangePasswordRequest,
    DeleteAccountRequest,
    UpdateProfileRequest,
    UserResponse,
)

# No route here takes a user id. The user always comes from the access token, so there is no
# id that someone could change to reach another account.
router = APIRouter(
    prefix="/users/me", tags=["your account"], responses=document_errors(HTTPStatus.UNAUTHORIZED)
)


@router.get("", summary="Show the signed-in user")
async def read_current_user(user: CurrentUserDep) -> UserResponse:
    return UserResponse.model_validate(user)


@router.patch(
    "",
    summary="Update your profile",
    responses=document_errors(HTTPStatus.BAD_REQUEST, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def update_profile(
    body: UpdateProfileRequest, user: CurrentUserDep, user_service: UserServiceDep
) -> UserResponse:
    user = await user_service.update_profile(user, full_name=body.full_name)
    return UserResponse.model_validate(user)


@router.post(
    "/change-password",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Change your password",
    responses=document_errors(
        HTTPStatus.BAD_REQUEST, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.TOO_MANY_REQUESTS
    ),
)
async def change_password(
    body: ChangePasswordRequest,
    user: CurrentUserDep,
    user_service: UserServiceDep,
    rate_limiter: RateLimiterDep,
    email_sender: EmailSenderDep,
    background_tasks: BackgroundTasks,
) -> None:
    """Logs out every device, including this one."""
    await rate_limiter.check(PASSWORD_CHECK_PER_ACCOUNT, str(user.id))
    email = await user_service.change_password(
        user,
        current_password=body.current_password.get_secret_value(),
        new_password=body.new_password.get_secret_value(),
    )
    background_tasks.add_task(deliver, email_sender, email)


@router.delete(
    "",
    status_code=HTTPStatus.NO_CONTENT,
    summary="Delete your account",
    responses=document_errors(
        HTTPStatus.BAD_REQUEST, HTTPStatus.UNPROCESSABLE_ENTITY, HTTPStatus.TOO_MANY_REQUESTS
    ),
)
async def delete_account(
    body: DeleteAccountRequest,
    user: CurrentUserDep,
    user_service: UserServiceDep,
    rate_limiter: RateLimiterDep,
    email_sender: EmailSenderDep,
    background_tasks: BackgroundTasks,
) -> None:
    """Deletes the account and everything that belongs to it. This cannot be undone."""
    await rate_limiter.check(PASSWORD_CHECK_PER_ACCOUNT, str(user.id))
    email = await user_service.delete_account(
        user, current_password=body.current_password.get_secret_value()
    )
    background_tasks.add_task(deliver, email_sender, email)
