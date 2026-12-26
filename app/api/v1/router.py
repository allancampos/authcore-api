"""Collects every version 1 router under one prefix."""

from fastapi import APIRouter

from app.api.v1 import admin, auth, health, users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(admin.router)
api_router.include_router(health.router)
