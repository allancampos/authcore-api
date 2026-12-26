"""Check a running system from the outside: uv run python scripts/smoke_test.py

It follows one user from registration to logout, through real HTTP and a real email. It needs
the test inbox (Mailpit), so it is for the Compose setup and not for production.
"""

import re
import secrets
import time

import httpx

API_URL = "http://127.0.0.1:8000/api/v1"
INBOX_URL = "http://127.0.0.1:8025/api/v1"


def read_token_from_email(address: str) -> str:
    """Wait for the email. The API sends it after it has answered."""
    for _ in range(50):
        found = httpx.get(f"{INBOX_URL}/search", params={"query": f"to:{address}"}).json()
        if found["messages"]:
            message = httpx.get(f"{INBOX_URL}/message/{found['messages'][0]['ID']}").json()
            match = re.search(r"token=(\S+)", message["Text"])
            if match:
                return match.group(1)
        time.sleep(0.2)
    raise SystemExit("No email with a token arrived.")


def expect(response: httpx.Response, status: int) -> httpx.Response:
    request = response.request
    if response.status_code != status:
        raise SystemExit(
            f"{request.method} {request.url.path}: expected {status}, "
            f"got {response.status_code} {response.text}"
        )
    print(f"ok  {request.method} {request.url.path} {status}")
    return response


def main() -> None:
    email = f"smoke-{secrets.token_hex(6)}@example.com"
    password = secrets.token_urlsafe(16)

    with httpx.Client(base_url=API_URL) as api:
        expect(api.get("/health"), 200)
        account = {"email": email, "password": password, "full_name": "Smoke Test"}
        expect(api.post("/auth/register", json=account), 202)
        token = read_token_from_email(email)
        expect(api.post("/auth/verify-email", json={"token": token}), 204)

        login = {"email": email, "password": password}
        tokens = expect(api.post("/auth/login", json=login), 200).json()
        tokens = expect(
            api.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}), 200
        ).json()

        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        expect(api.get("/users/me", headers=headers), 200)
        expect(api.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]}), 204)
        expect(api.get("/users/me", headers=headers), 401)  # logging out works at once
    print("The system works.")


if __name__ == "__main__":
    main()
