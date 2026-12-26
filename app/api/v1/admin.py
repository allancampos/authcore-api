import uuid
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import AdminDep, UserServiceDep, require_admin
from app.api.errors import document_errors
from app.schemas.user import AdminUserResponse, ChangeRoleRequest, UserPageResponse

# The check sits on the router, so a route added here later is protected from the start.
router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    responses=document_errors(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.UNPROCESSABLE_ENTITY
    ),
)


@router.get("/users", summary="List users, oldest first")
async def list_users(
    user_service: UserServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> UserPageResponse:
    page = await user_service.list_users(limit=limit, offset=offset)
    return UserPageResponse.model_validate(page)


@router.patch(
    "/users/{user_id}/role",
    summary="Change a user's role",
    responses=document_errors(HTTPStatus.BAD_REQUEST, HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT),
)
async def change_role(
    user_id: uuid.UUID, body: ChangeRoleRequest, admin: AdminDep, user_service: UserServiceDep
) -> AdminUserResponse:
    """Takes effect on the user's next request, because the role is not stored in the token."""
    user = await user_service.change_role(admin=admin, user_id=user_id, role=body.role)
    return AdminUserResponse.model_validate(user)
