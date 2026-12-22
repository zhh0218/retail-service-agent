import pytest
from fastapi.testclient import TestClient
from retail.api import create_app
from retail.snapshot import copy


def test_pilot_and_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("RETAIL_PILOT", "1")
    source = tmp_path / "source.sqlite3"
    c = TestClient(create_app(source))
    assert c.get("/health").json()["pilot"]
    assert c.get("/openapi.json").status_code == 404
    assert c.post("/test", json={"text": "测试"}).status_code == 403
    assert c.post("/api/sessions", json={"scope": "sandbox"}).status_code == 403
    state = c.post("/api/sessions", json={}).json()
    assert state["scope"] == "shared"
    url = "/api/sessions/" + state["session_id"]
    c.post(
        url + "/verify", json={"first_name": "Ivan", "last_name": "Hernandez", "zip": "92133"}
    ).raise_for_status()
    assert c.post(url + "/simulate", json={"action": "restore"}).status_code == 403
    assert c.post(url + "/reset").status_code == 403
    offer = c.post(url + "/message", json={"text": "咖啡机9bar，礼品卡付款"}).json()
    confirmed = {"version": offer["version"], "confirmed": True}
    receipt = c.post(url + "/confirm", json=confirmed).json()["receipt"]
    target = tmp_path / "backup.sqlite3"
    assert copy(source, target) == 1
    with pytest.raises(FileExistsError):
        copy(source, target)
    restored = tmp_path / "restored.sqlite3"
    assert copy(target, restored) == 1
    fresh = TestClient(create_app(restored))
    assert fresh.get(url).json()["receipt"] == receipt
    assert fresh.post(url + "/confirm", json=confirmed).json()["writes"] == 1
    monkeypatch.setenv("RETAIL_TENANT", "other")
    assert TestClient(create_app(restored)).get(url).status_code == 403
    monkeypatch.setenv("RETAIL_OPENAI_BASE_URL", "http://not-used.invalid")
    assert TestClient(create_app(restored)).get("/health").json()["mode"] == "offline"
    monkeypatch.setenv("RETAIL_PILOT_MODEL", "external")
    with pytest.raises(RuntimeError, match="offline"):
        create_app(restored)


def test_allow_only_internal_llama(monkeypatch):
    from retail import pilot
    from urllib.request import Request

    monkeypatch.setenv("RETAIL_PILOT_MODEL", "llama")
    for key in [
        "RETAIL_PLANNER_URL",
        "RETAIL_OPENAI_BASE_URL",
        "RETAIL_OPENAI_API_KEY",
        "RETAIL_PLANNER_KEY",
    ]:
        monkeypatch.setenv(key, "unused")
    model, planner = pilot.providers()
    for service in (model, planner):
        assert service.url == "http://llama:8080/v1/chat/completions"
        assert service.key is None and service.requester is pilot.internal
    with pytest.raises(OSError):
        pilot.internal(Request("http://unused.invalid"), timeout=1)
    with pytest.raises(OSError):
        pilot.internal(Request(pilot.URL, headers={"Authorization": "dummy"}), timeout=1)
    with pytest.raises(OSError):
        pilot.NoRedirect().redirect_request(None)
