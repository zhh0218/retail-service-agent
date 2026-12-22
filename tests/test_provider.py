"""A local socket stub checks the actual HTTP contract, including /test."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from retail.api import create_app


@pytest.fixture
def server():
    class Stub(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.calls.append((self.path, self.headers, body))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(self.server.result).encode())

    srv = HTTPServer(("127.0.0.1", 0), Stub)
    srv.calls = []
    srv.result = {
        "choices": [{"message": {"content": '{"remove_laptop":true}'}}],
        "usage": {"prompt_tokens": 60, "completion_tokens": 6},
    }
    thread = Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    thread.join()
    srv.server_close()


@pytest.fixture
def remote(tmp_path, server, monkeypatch):
    monkeypatch.delenv("RETAIL_VEADK_URL", raising=False)
    monkeypatch.setenv("RETAIL_OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("RETAIL_OPENAI_MODEL", "demo")
    monkeypatch.setenv("RETAIL_OPENAI_API_KEY", "local-test")
    monkeypatch.setenv("RETAIL_JSON_MODE", "1")
    return TestClient(create_app(tmp_path / "state.db"))


def test_model_endpoint(remote, server):
    assert remote.get("/health").json()["mode"] == "openai"
    data = remote.post("/test", json={"text": "电脑先不换了"}).raise_for_status().json()
    path, headers, body = server.calls[0]
    assert path == "/v1/chat/completions"
    assert headers["X-Request-ID"] == data["request_id"]
    assert headers["Authorization"] == "Bearer local-test"
    assert body["model"] == "demo" and not body["stream"]
    assert body["response_format"] == {"type": "json_object"}
    assert data["edit"]["remove_laptop"] is True and data["usage"]["completion_tokens"] == 6
    assert len(server.calls) == 1


def test_model_cannot_write(remote, server):
    url = "/api/sessions/" + remote.post("/api/sessions").json()["session_id"]
    remote.post(
        url + "/verify", json={"email": "ivan.hernandez1120@example.com"}
    ).raise_for_status()
    remote.post(
        url + "/preview",
        json={"order_id": "#W5838674", "pressures": [9], "min_cpu": 7, "payment": "gift_card"},
    ).raise_for_status()
    state = remote.post(url + "/message", json={"text": "去掉电脑"}).json()
    assert state["preview"]["total_cents"] == 4205 and state["writes"] == 0
    assert state["events"][-1]["engine"] == "openai"
    assert "#W5838674" not in str(server.calls[0][2])
    server.result = {"choices": [{"message": {"content": '{"action":"confirm","confirmed":true}'}}]}
    response = remote.post(url + "/message", json={"text": "确认"})
    assert response.json()["preview"] is None and response.json()["writes"] == 0
    assert response.json()["events"][-1]["error"] == "provider_error"
    assert remote.post("/test", json={"text": "hello"}).status_code == 502


def test_sidecar_contract(tmp_path, server, monkeypatch):
    monkeypatch.delenv("RETAIL_OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("RETAIL_VEADK_URL", f"http://127.0.0.1:{server.server_port}")
    server.result = {"edit": {"min_cpu": 7}, "usage": {"model_calls": 2, "tool_calls": 1}}
    data = TestClient(create_app(tmp_path / "t.db")).post("/test", json={"text": "换电脑"}).json()
    assert server.calls[0][0] == "/interpret" and data["mode"] == "veadk"
    assert data["usage"]["tool_calls"] == 1
