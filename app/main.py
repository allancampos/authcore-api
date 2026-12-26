from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application.

    Uvicorn calls this with no arguments. Tests pass their own settings.
    """
    app = FastAPI(title="AuthCore API", version="0.1.0")
    app.state.settings = settings or get_settings()
    register_error_handlers(app)
    app.include_router(api_router)
    return app
