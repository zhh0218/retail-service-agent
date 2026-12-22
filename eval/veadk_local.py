"""Live local Qwen tool-use check. No real API key. Only loopback sockets are allowed."""

import json
import os
import socket
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from scripts.smoke_veadk import local_only

CASES = [
    ("笔记本换最便宜的i7或更高", {}, {"min_cpu": 7}),
    ("咖啡机找8 bar，没有就看9、7，用礼品卡", {}, {"pressures": [8, 9, 7], "payment": "gift_card"}),
    (
        "电脑先不换了",
        {"pressures": [8, 9, 7], "min_cpu": 7, "payment": "gift_card"},
        {"remove_laptop": True},
    ),
    (
        "我先不换咖啡机，电脑照旧换便宜的i7",
        {"pressures": [8, 9, 7], "min_cpu": 7},
        {"remove_coffee": True, "min_cpu": 7},
    ),
    (
        "还想把笔记本换成最便宜的i7或以上",
        {"pressures": [8, 9, 7], "payment": "gift_card"},
        {"min_cpu": 7},
    ),
    (
        "把电脑从清单中去掉，其他都留着",
        {"pressures": [8, 9, 7], "min_cpu": 7, "payment": "gift_card"},
        {"remove_laptop": True},
    ),
    ("付款改刷信用卡吧", {"min_cpu": 7, "payment": "gift_card"}, {"payment": "credit_card"}),
]


def main():
    os.environ.update(
        MODEL_AGENT_NAME="local-qwen",
        MODEL_AGENT_API_KEY="local",
        MODEL_AGENT_API_BASE="http://127.0.0.1:18183/v1",
        LITELLM_LOCAL_MODEL_COST_MAP="True",
        NO_PROXY="localhost,127.0.0.1",
        OTEL_SDK_DISABLED="true",
    )
    with patch.object(socket.socket, "connect", local_only):
        from fastapi.testclient import TestClient
        from integrations.veadk_service import app
        from retail.dialogue import Edit
        from importlib.metadata import version

        report = {
            "model": "local-qwen",
            "veadk": version("veadk-python"),
            "litellm": version("litellm"),
            "rows": [],
        }
        target = Path("var/veadk-local.json")
        target.parent.mkdir(exist_ok=True)
        with TestClient(app) as client:
            for text, prefs, expected in CASES:
                rid = uuid4().hex
                start = perf_counter()
                response = client.post(
                    "/interpret",
                    headers={"X-Request-ID": rid},
                    json={"text": text, "preferences": prefs},
                )
                result = response.json()
                elapsed = round((perf_counter() - start) * 1000, 2)
                passed = (
                    response.status_code == 200
                    and result["usage"]["tool_calls"] == 1
                    and result["edit"] == Edit(**expected).model_dump()
                )
                row = dict(
                    request_id=rid,
                    text=text,
                    preferences=prefs,
                    expected=expected,
                    http_status=response.status_code,
                    result=result,
                    elapsed_ms=elapsed,
                    passed=passed,
                )
                print("RESULT", json.dumps(row, ensure_ascii=False), flush=True)
                report["rows"].append(row)
                target.write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
                )
        print("Exact edits", sum(r["passed"] for r in report["rows"]), "/", len(report["rows"]))
        if not all(r["passed"] for r in report["rows"][:3]):
            raise SystemExit("One of the three core edits failed. Review var/veadk-local.json.")


if __name__ == "__main__":
    main()
