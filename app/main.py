from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_error_handlers
from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.database import build_engine, build_session_factory
from app.core.email import SmtpEmailSender
from app.core.logging import configure_logging
from app.core.rate_limit import RateLimiter


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application.

    Uvicorn calls this with no arguments. Tests pass their own settings.
    """
    configure_logging()
    settings = settings or get_settings()
    engine = build_engine(str(settings.database_url))  # connects on first use, not here

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        # Close the pooled connections at shutdown.
        await app.state.rate_limiter.close()
        await engine.dispose()

    app = FastAPI(title="AuthCore API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    app.state.email_sender = SmtpEmailSender(settings)
    app.state.rate_limiter = RateLimiter(str(settings.redis_url))
    register_error_handlers(app)
    app.include_router(api_router)
    # Browsers block other websites from reading our responses unless we allow them here.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Retry-After"],
    )
    return app
