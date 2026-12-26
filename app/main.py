from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.database import build_engine, build_session_factory
from app.core.email import SmtpEmailSender


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application.

    Uvicorn calls this with no arguments. Tests pass their own settings.
    """
    settings = settings or get_settings()
    engine = build_engine(str(settings.database_url))  # connects on first use, not here

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()  # close the pooled connections at shutdown

    app = FastAPI(title="AuthCore API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    app.state.email_sender = SmtpEmailSender(settings)
    register_error_handlers(app)
    app.include_router(api_router)
    return app
