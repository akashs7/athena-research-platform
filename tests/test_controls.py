import hashlib
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from monitor import app as web

HOST = "https://athena.s7labs.dev"
HEADERS = {"Origin": HOST, "X-Athena": "paper"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.chdir("monitor")
    monkeypatch.setattr(web, "password_hash", lambda: hashlib.sha256(b"test-only").hexdigest())
    web.sessions.clear()
    with TestClient(web.app, base_url=HOST) as browser:
        yield browser


def test_no_anonymous_access(client):
    assert "Operator access key" in client.get("/").text
    for url in ("/api/session", "/api/paper", "/api/lab/sessions"):
        assert client.get(url).status_code == 401
    assert client.post("/api/lab/run", headers=HEADERS, json={"dataset":"demo"}).status_code == 401
    assert client.post("/api/commands", headers=HEADERS, json={}).status_code == 401
    assert client.post("/login", headers=HEADERS, json={"password":"bad"}).status_code == 401


def test_controls_expiry_and_origin(client):
    res = client.post("/login", headers=HEADERS, json={"password":"test-only"})
    assert res.status_code == 200 and "HttpOnly" in res.headers["set-cookie"]
    assert "Paper controls" in client.get("/").text
    assert "Research Lab" in client.get("/").text
    assert client.post("/api/lab/run", json={"dataset":"demo"}).status_code == 403
    for invalid in ({"hold":0}, {"account":"nifty-forward"}, {"spread":999}, {"threshold":-1}):
        assert client.post("/api/lab/run", headers=HEADERS, json=dict(dataset="demo", **invalid)).status_code == 422
    assert client.post("/api/lab/run", headers=HEADERS, json={"dataset":"demo"}).json()["demo"]
    body = dict(command="pause", token=str(uuid4()))
    for headers in ({"Origin": HOST}, dict(HEADERS, Origin="https://bad.invalid")):
        assert client.post("/api/commands", headers=headers, json=body).status_code == 403
    assert client.post("/api/commands", headers=HEADERS, json=dict(body,command="reset")).status_code == 422
    web.sessions[client.cookies["athena_session"]] = 0
    assert client.post("/api/commands", headers=HEADERS, json=body).status_code == 401


def test_logout(client):
    client.post("/login", headers=HEADERS, json={"password":"test-only"})
    token = client.cookies["athena_session"]
    assert client.post("/logout", headers=HEADERS).status_code == 200
    assert token not in web.sessions
    assert client.get("/api/paper").status_code == 401


def test_access_only(client, monkeypatch):
    import time
    from types import SimpleNamespace
    import jwt
    from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key

    private = generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(web, "ACCESS", True)
    monkeypatch.setattr(web, "ISSUER", "https://example.cloudflareaccess.com")
    monkeypatch.setattr(web, "AUD", "a"*64)
    monkeypatch.setattr(web, "keys", SimpleNamespace(
        get_signing_key_from_jwt=lambda _: SimpleNamespace(key=private.public_key())))
    now = int(time.time())
    claims = dict(iss=web.ISSUER, aud=[web.AUD], exp=now+300, iat=now,
                  sub="example", email="test@example.org", type="app")

    def headers(**changes):
        token = jwt.encode(dict(claims, **changes), private, algorithm="RS256")
        return {**HEADERS, "Cf-Access-Jwt-Assertion":token}

    assert client.get("/", headers=headers()).status_code == 200
    assert client.get("/", headers={"Cf-Access-Authenticated-User-Email":"test@example.org"}).status_code == 401
    assert client.post("/login", headers=HEADERS, json={"password":"test-only"}).status_code == 401
    for bad in (dict(aud="other"), dict(iss="wrong"), dict(exp=now-1), dict(email=""), dict(type="org")):
        assert client.get("/api/paper", headers=headers(**bad)).status_code == 401
    assert client.post("/logout", headers=headers()).json()["redirect"] == "/cdn-cgi/access/logout"
