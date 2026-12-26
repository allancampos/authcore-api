import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel, Field


class PasswordInput(BaseModel):
    password: str = Field(min_length=15)


@pytest.fixture
def app(app: FastAPI) -> FastAPI:
    """The real app plus two routes that exist only to fail."""

    @app.post("/validate")
    async def validate(body: PasswordInput) -> None: ...

    @app.get("/crash")
    async def crash() -> None:
        raise RuntimeError("secret database details")

    return app


async def test_unknown_path_uses_the_error_format(client: AsyncClient) -> None:
    response = await client.get("/nope")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "code": "not_found",
        "detail": "Not Found",
    }


async def test_error_response_keeps_http_headers(client: AsyncClient) -> None:
    response = await client.post("/api/v1/health")

    assert response.status_code == 405
    assert response.headers["allow"] == "GET"


async def test_body_that_is_not_text_is_a_client_error(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/login", content=b"\xff", headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "bad_request"


async def test_validation_error_names_the_field_but_not_its_value(client: AsyncClient) -> None:
    response = await client.post("/validate", json={"password": "hunter2"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert [error["field"] for error in body["errors"]] == ["body.password"]
    assert "hunter2" not in response.text


async def test_unexpected_error_hides_the_cause(client: AsyncClient) -> None:
    response = await client.get("/crash")

    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "secret database details" not in response.text
