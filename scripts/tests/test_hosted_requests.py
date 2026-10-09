from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from hosted_runtime import HostedRequestGuard


@pytest.fixture
def guarded(tmp_path, monkeypatch):
    monkeypatch.setenv("MCR_PRIVATE_HOSTED", "1")
    monkeypatch.setenv("MCR_HOSTED_PROFILE", "canonical")
    monkeypatch.setenv("MCR_CONTROL_DIR", str(tmp_path))
    monkeypatch.setenv("MCR_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("MCR_ALLOWED_ORIGINS", "https://testserver")
    (tmp_path / "armed").touch()
    app = FastAPI()
    calls = []
    @app.get("/api/system/narrative")
    def paid_get():
        calls.append(1)
        return {"synthetic": True}
    @app.get("/api/health")
    def health():
        return {"status": "ok"}
    app.add_middleware(HostedRequestGuard)
    return TestClient(app, client=("127.0.0.1", 9000)), calls


@pytest.mark.parametrize("headers", [{}, {"Origin": "null", "X-MCR-Operator-Request": "1"},
    {"Origin": "https://evil.test", "X-MCR-Operator-Request": "1"},
    {"Sec-Fetch-Site": "cross-site", "X-MCR-Operator-Request": "1"},
    {"Host": "evil.test", "X-Forwarded-Host": "testserver", "X-MCR-Operator-Request": "1"}])
def test_browser_or_forwarding_bypass_cannot_dispatch_paid_get(guarded, headers):
    client, calls = guarded
    assert client.get("/api/system/narrative", headers=headers).status_code == 403
    assert calls == []


def test_marker_with_missing_origin_supports_private_cli(guarded):
    client, calls = guarded
    assert client.get("/api/system/narrative", headers={"X-MCR-Operator-Request": "1"}).status_code == 200
    assert calls == [1]


def test_same_origin_browser_and_health(guarded):
    client, _ = guarded
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/system/narrative", headers={"Origin": "https://testserver", "X-MCR-Operator-Request": "1", "Sec-Fetch-Site": "same-origin"}).status_code == 200


@pytest.mark.parametrize("state", ["synthetic", "fenced", "unarmed"])
def test_inactive_profiles_never_dispatch_paid_get(guarded, monkeypatch, tmp_path, state):
    if state == "synthetic":
        monkeypatch.setenv("MCR_HOSTED_PROFILE", state)
    elif state == "fenced":
        (tmp_path / "fenced").touch()
    else:
        (tmp_path / "armed").unlink()
    client, calls = guarded
    assert client.get("/api/system/narrative", headers={"X-MCR-Operator-Request": "1"}).status_code == 503
    assert calls == []
