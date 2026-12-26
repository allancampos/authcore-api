import pytest
from httpx import AsyncClient

from app.core.config import Settings

SITE = "https://app.example.com"


@pytest.fixture
def settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"cors_origins": [SITE]})


async def test_listed_website_may_call_the_api(client: AsyncClient) -> None:
    """Before a request like this one, a browser sends OPTIONS to ask for permission."""
    headers = {
        "Origin": SITE,
        "Access-Control-Request-Method": "PATCH",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    response = await client.options("/api/v1/users/me", headers=headers)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == SITE


async def test_other_websites_get_no_permission(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={"Origin": "https://evil.example"})

    assert "access-control-allow-origin" not in response.headers
