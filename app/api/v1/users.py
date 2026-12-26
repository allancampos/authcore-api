from http import HTTPStatus

from fastapi import APIRouter

from app.api.dependencies import CurrentUserDep
from app.api.errors import document_errors
from app.schemas.user import UserResponse

router = APIRouter(
    prefix="/users", tags=["users"], responses=document_errors(HTTPStatus.UNAUTHORIZED)
)


@router.get("/me", summary="Show the signed-in user")
async def read_current_user(user: CurrentUserDep) -> UserResponse:
    return UserResponse.model_validate(user)
