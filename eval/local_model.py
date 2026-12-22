"""Opt-in end-to-end conversation against a local llama.cpp chat server. No API key."""

from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from retail.api import create_app
from retail.provider import Interpreter


def run():
    model = Interpreter(
        "openai", "http://127.0.0.1:18183/v1/chat/completions", "local-qwen", timeout=120
    )
    with tempfile.TemporaryDirectory() as state:
        with TestClient(create_app(Path(state) / "session.sqlite", model)) as api:
            sid = api.post("/api/sessions").json()["session_id"]
            url = "/api/sessions/" + sid + "/"
            identity = dict(first_name="Ivan", last_name="Hernandez", zip="92133")
            api.post(url + "verify", json=identity).raise_for_status()
            for text, total in [
                ("咖啡机找8 bar，没有就看9、7，用礼品卡", 4205),
                ("笔记本换最便宜的i7或更高", 4255),
                ("电脑先不换了", 4205),
                ("把笔记本处理器的要求提高到i9", 28090),
                ("这笔换货要走信用卡", 28090),
            ]:
                state = api.post(url + "message", json={"text": text}).raise_for_status().json()
                trace = state["events"][-1]
                cents = (state.get("preview") or {}).get("total_cents")
                print(text, state["preferences"], cents, trace, flush=True)
                assert trace["engine"] == "openai" and trace.get("prompt_tokens", 0) > 0
                assert cents == total and state["writes"] == 0
                if total == 28090:
                    assert state["preview"]["can_confirm"] == ("信用卡" in text)
            print("PASS  5 live local inference turns. No order submitted.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    run()
