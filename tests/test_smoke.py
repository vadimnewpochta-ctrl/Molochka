"""Дымовые тесты: health, /docs, OpenAPI, авторизация."""
import pytest


@pytest.mark.asyncio
async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["db"] is True


@pytest.mark.asyncio
async def test_openapi_schema(client):
    resp = await client.get("/openapi.json")
    assert resp.status_code == 200
    schema = resp.json()
    assert "paths" in schema
    assert "/api/auth/login" in schema["paths"]
    assert "/api/batches" in schema["paths"]


@pytest.mark.asyncio
async def test_docs_redirect(client):
    resp = await client.get("/docs")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_root_redirect(client):
    resp = await client.get("/", follow_redirects=False)
    assert resp.status_code in (302, 307)


@pytest.mark.asyncio
async def test_login_wrong_password(client):
    resp = await client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert resp.status_code in (401, 429)


@pytest.mark.asyncio
async def test_login_admin(client):
    resp = await client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_me(auth_headers, client):
    resp = await client.get("/api/auth/me", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["login"] == "admin"
    assert data["role"] == "admin"
    # Администратор получает полный набор прав
    assert "users:write" in data["permissions"]
    assert "batches:lab" in data["permissions"]


@pytest.mark.asyncio
async def test_unauthorized(client):
    resp = await client.get("/api/batches")
    assert resp.status_code == 401