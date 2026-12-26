import logging
from http import HTTPStatus
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import SessionDep

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


@router.get("/health", summary="Check that the API can reach its database")
async def read_health(session: SessionDep) -> HealthResponse:
    try:
        await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as error:  # asyncpg raises OSError when it cannot connect
        logger.exception("Health check could not reach the database")
        raise HTTPException(
            HTTPStatus.SERVICE_UNAVAILABLE, detail="The database is not reachable."
        ) from error
    return HealthResponse()
