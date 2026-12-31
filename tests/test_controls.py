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
    for url in ("/api/session", "/api/paper", "/api/lab/sessions", "/api/reconciliation", "/api/operations"):
        assert client.get(url).status_code == 401
    assert client.post("/api/lab/run", headers=HEADERS, json={"dataset":"demo"}).status_code == 401
    assert client.post("/api/commands", headers=HEADERS, json={}).status_code == 401
    assert client.post("/login", headers=HEADERS, json={"password":"bad"}).status_code == 401


def test_operations_reports(client, monkeypatch, tmp_path):
    calendar = tmp_path/"calendar.json"
    calendar.write_text('{"2020-01-01":["09:15","15:30"]}')
    monkeypatch.setattr(web, "CALENDAR", calendar)
    monkeypatch.setattr(web, "REPORTS", tmp_path)
    client.post("/login", headers=HEADERS, json={"password":"test-only"})
    url = "/api/operations"
    (tmp_path/"2020-01-01.previous.json").write_text("{}")
    assert client.get(url).json()["days"] == []
    (tmp_path/"2020-01-01.timeline.json").write_text('{"day":"2020-01-01","rows":[]}')
    assert client.get(url).json()["timeline"]["rows"] == []
    import json
    stamp = "2020-01-01T04:00:00+00:00"
    (tmp_path/"2020-01-01.intraday.json").write_text(json.dumps(dict(day="2020-01-01",
        reconciliation=dict(generated_at=stamp, cross_broker=dict(examples=["private"],
            series=[dict(at=stamp, matched=5, raw="private")])))))
    data = client.get(url).json()
    assert data["brokers"]["series"] == [dict(at=stamp, matched=5)]
    assert "private" not in json.dumps(data)
    assert client.get(url+"?day=2020-01-02").status_code == 404
    assert client.get(url+"?day=../password").status_code == 422


def test_report_publication(client, monkeypatch, tmp_path):
    import json
    calendar = tmp_path/"calendar.json"
    calendar.write_text(json.dumps({d:["09:15","15:30"] for d in
                                    ["2020-01-02","2020-01-03","2099-01-01"]}))
    monkeypatch.setattr(web, "CALENDAR", calendar)
    monkeypatch.setattr(web, "REPORTS", tmp_path)
    client.post("/login", headers=HEADERS, json={"password":"test-only"})
    url = "/api/reconciliation"
    for suffix in ("intraday.json", "previous.json", "tmp"):
        (tmp_path/("2020-01-03."+suffix)).write_text("{}")
    (tmp_path/"2099-01-01.json").write_text("{}")
    assert client.get(url).json()["days"] == []
    assert client.get(url+"?day=2099-01-01").status_code == 404
    assert client.get(url+"?day=../password").status_code == 422
    for day in ("2020-01-02", "2020-01-03"):
        path = tmp_path/(day+".json")
        report = dict(day=day, deterministic=True)
        path.write_text(json.dumps(report))
        assert client.get(url+"?day="+day).json()["report"] is None
        report["reconciliation"] = dict(day=day, through_exclusive_ist="15:30", local={},
            generated_at=day+"T10:03:00+00:00", minute_reference={}, daily_reference={})
        path.write_text(json.dumps(report))
    assert client.get(url).json()["days"] == ["2020-01-03","2020-01-02"]
    assert client.get(url).json()["report"] == report
    assert client.get(url+"?day=2020-01-02").json()["report"]["day"] == "2020-01-02"
    report["reconciliation"]["daily_reference"] = {"closing":25000}
    path.write_text(json.dumps(report))
    assert client.get(url).json()["report"] == report
    report["reconciliation"]["through_exclusive_ist"] = "11:35"
    path.write_text(json.dumps(report))
    assert client.get(url).status_code == 503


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
