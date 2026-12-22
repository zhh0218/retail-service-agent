"""Use a test-only socket mapping for Compose DNS, with an actual local llama.cpp process."""

import json
import os
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from retail.api import create_app
from retail import pilot


def run(db):
    env = {
        "RETAIL_PILOT": "1",
        "RETAIL_PILOT_MODEL": "offline",
        "RETAIL_PLANNER_URL": "http://unused.invalid/v1",
        "RETAIL_VEADK_URL": "http://unused.invalid",
        "RETAIL_OPENAI_BASE_URL": "http://unused.invalid/v1",
        "RETAIL_OPENAI_API_KEY": "dummy",
        "RETAIL_PLANNER_KEY": "dummy",
        "HTTP_PROXY": "http://unused.invalid",
    }
    mapped = []
    connect = socket.create_connection

    def route(address, *args, **kwargs):
        if address != ("llama", 8080):
            raise AssertionError("unexpected network connection")
        mapped.append("llama:8080")
        return connect(("127.0.0.1", 18183), *args, **kwargs)

    def client():
        return TestClient(create_app(db))

    with patch.dict(os.environ, env), patch("socket.create_connection", route):
        offline = client()
        url = "/api/sessions/" + offline.post("/api/sessions", json={}).json()["session_id"]
        offline.post(
            url + "/verify", json=dict(first_name="Ivan", last_name="Hernandez", zip="92133")
        ).raise_for_status()
        phrase = {"strategy": "agent", "text": "咖啡机找8 bar，没有就看9、7，用礼品卡"}
        assert offline.post(url + "/message", json=phrase).status_code == 503
        assert mapped == []
        os.environ["RETAIL_PILOT_MODEL"] = "llama"
        model = client()
        assert model.get("/health").json()["planner"]
        assert model.post("/test", json={"text": "test"}).status_code == 403
        state = model.post(url + "/message", json=phrase).raise_for_status().json()
        assert state["plan"]["status"] == "awaiting_confirmation" and not state["writes"]
        assert (
            len(mapped) == 1 + len(state["plan"]["steps"])
            and state["preview"]["total_cents"] == 4205
        )
        os.environ["RETAIL_PILOT_MODEL"] = "offline"
        recovered = client()
        assert not recovered.get("/health").json()["planner"]
        assert recovered.get(url).json()["preview"] == state["preview"]
        assert recovered.post(url + "/message", json=phrase).status_code == 503
        return dict(
            mode_sequence=["offline", "llama", "offline"],
            model=pilot.MODEL,
            endpoint=pilot.URL,
            test_only_mapping="127.0.0.1:18183",
            connections=len(mapped),
            steps=[i["tool"] for i in state["plan"]["steps"]],
            amount_cents=state["preview"]["total_cents"],
            preserved=True,
            writes=state["writes"],
            container=False,
        )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        result = run(Path(tmp) / "pilot.db")
        Path("var/pilot-switch.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf8"
        )
        print(result)
