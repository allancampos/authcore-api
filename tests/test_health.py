import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import PostgresDsn

from app.core.config import Settings
from app.main import create_app


async def test_health_reports_ok(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_works_through_the_apps_own_connection(
    settings: Settings, database: str
) -> None:
    """Nothing is replaced here: real engine, real session, real startup and shutdown."""
    app = create_app(settings)
    transport = ASGITransport(app=app)

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        response = await client.get("/api/v1/health")

    assert response.status_code == 200


async def test_health_reports_an_unreachable_database(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    nobody_listens_here = PostgresDsn("postgresql+asyncpg://user:hunter2@127.0.0.1:1/none")
    app = create_app(settings.model_copy(update={"database_url": nobody_listens_here}))
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json()["code"] == "service_unavailable"
    assert "127.0.0.1" not in response.text
    assert "could not reach the database" in caplog.text  # the operator does learn about it


async def test_swagger_documentation_is_available(client: AsyncClient) -> None:
    response = await client.get("/docs")

    assert response.status_code == 200
