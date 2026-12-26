from httpx import AsyncClient


async def test_health_reports_ok(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_swagger_documentation_is_available(client: AsyncClient) -> None:
    response = await client.get("/docs")

    assert response.status_code == 200
