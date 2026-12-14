import asyncio

from app.services import user_service
from tests.conftest import TestingAsyncSession


def _get_reset_token_from_db(email: str) -> str | None:
    async def _inner():
        async with TestingAsyncSession() as session:
            u = await user_service.get_by_email(session, email)
            return u.reset_token if u else None

    return asyncio.run(_inner())


def test_register_login_and_secure_forgot_password(client):
    # Register
    r_reg = client.post("/api/v1/auth/register", json={"email": "new@demo.com", "password": "Password123"})
    assert r_reg.status_code == 201
    assert r_reg.json()["email"] == "new@demo.com"

    # Duplicate email -> 409
    assert (
        client.post("/api/v1/auth/register", json={"email": "new@demo.com", "password": "Password123"}).status_code
        == 409
    )

    # Login
    r_login = client.post(
        "/api/v1/auth/login",
        data={"username": "new@demo.com", "password": "Password123"},
    )
    assert r_login.status_code == 200
    token = r_login.json()["access_token"]

    # Me
    r_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r_me.status_code == 200
    assert r_me.json()["email"] == "new@demo.com"

    # Forgot password: KHÔNG bao giờ lộ reset_token trong HTTP response (chống Account Takeover)
    r_forgot = client.post("/api/v1/auth/forgot-password", json={"email": "new@demo.com"})
    assert r_forgot.status_code == 200
    assert "reset_token" not in r_forgot.json()

    # Non-existent email cũng trả 200 giống hệt (chống User Enumeration)
    r_unknown = client.post("/api/v1/auth/forgot-password", json={"email": "ghost@demo.com"})
    assert r_unknown.status_code == 200
    assert r_unknown.json() == r_forgot.json()

    # Lấy mã out-of-band từ DB kiểm thử để xác minh luồng đổi mật khẩu
    reset_token = _get_reset_token_from_db("new@demo.com")
    assert reset_token and len(reset_token) >= 16

    r_reset = client.post(
        "/api/v1/auth/reset-password",
        json={"email": "new@demo.com", "reset_token": reset_token, "new_password": "NewPassword456"},
    )
    assert r_reset.status_code == 200

    # Login with new password
    assert (
        client.post(
            "/api/v1/auth/login",
            data={"username": "new@demo.com", "password": "NewPassword456"},
        ).status_code
        == 200
    )


def test_api_key_authentication(client, api_key_headers):
    # Missing auth -> 401
    assert client.get("/api/v1/auth/me").status_code == 401

    # Invalid API Key -> 401
    r_bad = client.get("/api/v1/auth/me", headers={"X-API-Key": "wrong-api-key"})
    assert r_bad.status_code == 401

    # Valid X-API-Key -> 200 with admin privileges
    r_ok = client.get("/api/v1/auth/me", headers=api_key_headers)
    assert r_ok.status_code == 200
    assert r_ok.json()["role"] == "admin"

    r_users = client.get("/api/v1/users", headers=api_key_headers)
    assert r_users.status_code == 200
    assert len(r_users.json()) >= 1


def test_production_config_rejects_default_secrets():
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            secret_key="dev-only-change-in-env-secret-key-32chars",
            api_key="dev-only-change-in-env-api-key",
            admin_password="ChangeMe@12345",
        )

    ok_cfg = Settings(
        _env_file=None,
        environment="production",
        secret_key="a-very-strong-production-secret-key-32chars-plus",
        api_key="prod-api-key-9876543210",
        admin_password="ProdStrongPassword@2026!",
    )
    assert ok_cfg.environment == "production"
