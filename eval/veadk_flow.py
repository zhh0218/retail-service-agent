"""Run a local-only VeADK service in the SDK venv and exercise the web API in this venv."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from scripts.smoke_veadk import local_only

ROOT = Path(__file__).resolve().parents[1]


def serve(port):
    os.environ.update(
        MODEL_AGENT_NAME="local-qwen",
        MODEL_AGENT_API_KEY="local",
        MODEL_AGENT_API_BASE="http://127.0.0.1:18183/v1",
        LITELLM_LOCAL_MODEL_COST_MAP="True",
        OTEL_SDK_DISABLED="true",
    )
    with patch.object(socket.socket, "connect", local_only):
        import uvicorn

        uvicorn.run("integrations.veadk_service:app", host="127.0.0.1", port=port, access_log=False)


def main():
    from fastapi.testclient import TestClient
    from scripts.cost import report

    venv = ROOT / ".venv-ve"
    exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = os.environ.copy()
    if os.name == "nt":
        base = subprocess.check_output(
            [str(exe), "-c", "import sys;print(sys._base_executable)"], text=True
        ).strip()
        exe = Path(base)
        env["PYTHONPATH"] = str(venv / "Lib/site-packages")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    target = ROOT / "var"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        os.environ.update(
            RETAIL_VEADK_URL=f"http://127.0.0.1:{port}",
            RETAIL_DB=str(Path(tmp) / "demo.db"),
            RETAIL_MODEL_TIMEOUT="120",
        )
        from retail.api import app

        proc = subprocess.Popen(
            [str(exe), "-m", "eval.veadk_flow", "--serve", str(port)], cwd=ROOT, env=env
        )
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    raise RuntimeError("VeADK process stopped")
                with socket.socket() as sock:
                    if sock.connect_ex(("127.0.0.1", port)) == 0:
                        break
                time.sleep(0.1)
            else:
                raise TimeoutError("VeADK process unavailable")
            with TestClient(app) as client:
                sid = client.post("/api/sessions").raise_for_status().json()["session_id"]

                def post(action, **payload):
                    return (
                        client.post(f"/api/sessions/{sid}/{action}", json=payload)
                        .raise_for_status()
                        .json()
                    )

                post("verify", first_name="Ivan", last_name="Hernandez", zip="92133")
                trace = []
                for phrase, total in [
                    ("咖啡机找8 bar，没有就看9、7，用礼品卡", 4205),
                    ("还想把笔记本换成最便宜的i7或以上", 4255),
                    ("电脑先不换了", 4205),
                ]:
                    state = post("message", text=phrase)
                    event = state["events"][-1]
                    amount = (state["preview"] or {}).get("total_cents")
                    trace.append(
                        dict(text=phrase, actual_cents=amount, expected_cents=total, event=event)
                    )
                    print("STEP", phrase, amount, event, flush=True)
                    assert not state["writes"] and amount == total and event["tool_calls"] == 1
                version = state["version"]
                final = post("confirm", version=version, confirmed=True)
                retry = post("confirm", version=version, confirmed=True)
                assert final["receipt"] == retry["receipt"] and retry["writes"] == 1
                data = dict(
                    model="local-qwen",
                    trace=trace,
                    receipt=final["receipt"],
                    events=retry["events"],
                    cost=report(retry["events"], 0, 0),
                )
                (target / "veadk-flow.json").write_text(
                    json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
                )
                print("PASS: three VeADK edits, one simulated exchange and one retry")
        finally:
            proc.terminate()
            proc.wait(timeout=20)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Please run without -O")
    os.environ.update(NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1")
    os.environ.pop("RETAIL_OPENAI_BASE_URL", None)
    if len(sys.argv) > 1 and sys.argv[1] == "--serve":
        serve(int(sys.argv[2]))
    else:
        main()
