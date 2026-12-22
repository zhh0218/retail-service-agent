"""Independent black-box check. Starts a private process with a disposable DB."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]


def request(url, data=None, expected=200, method=None):
    body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
    q = Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        response = build_opener(ProxyHandler({})).open(q, timeout=45)
    except HTTPError as error:
        response = error
    with response:
        raw = response.read()
        if response.code != expected:
            raise AssertionError(
                f"{q.get_method()} {q.selector}: {response.code}, expected {expected}: {raw[:300]}"
            )
        return json.loads(raw)


@contextmanager
def start(directory, port=None, *, config=None):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port or 0))
        port = str(sock.getsockname()[1])
    env = os.environ.copy()
    env["RETAIL_DB"] = str(Path(directory) / "demo.db")
    for key in list(env):
        if key.startswith("RETAIL_") and key != "RETAIL_DB":
            env.pop(key)
    env.update(config or {})
    # Launch the interpreter directly on Windows. The venv launcher otherwise
    # spawns a child which could outlive the disposable server process.
    exe = sys.executable
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        exe = sys._base_executable
        env["PYTHONPATH"] = str(Path(sys.prefix) / "Lib" / "site-packages")
    cmd = [exe, "-m", "uvicorn", "retail.api:app", "--port", port, "--host", "127.0.0.1"]
    with (Path(directory) / f"server-{port}.log").open("w") as log:
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = "http://127.0.0.1:" + port
    try:
        for _ in range(300):
            if proc.poll() is not None:
                raise RuntimeError(
                    (Path(directory) / f"server-{port}.log").read_text(errors="replace")[-2000:]
                )
            try:
                request(url + "/health")
                break
            except URLError:
                time.sleep(0.15)
        else:
            raise TimeoutError("Server did not start")
        yield url
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=30)


def run():
    import sqlite3
    from contextlib import closing

    with tempfile.TemporaryDirectory() as tmp:
        with start(tmp) as base:
            session = request(base + "/api/sessions", {})
            path = "/api/sessions/" + session["session_id"]

            def post(action, data=None, status=200):
                return request(base + path + "/" + action, data or {}, status)

            def send(text):
                return post("message", {"text": text})

            post("message", {"text": "给我报价"}, 403)
            post("verify", {"first_name": "Ivan", "last_name": "Hernandez", "zip": "92133"})
            post("preview", {"order_id": "#OTHER", "pressures": [9]}, 403)
            first = send("咖啡机保留容量和类型，先找 8 bar，没有就看 9、7。用礼品卡。")
            assert first["preview"]["total_cents"] == 4205 and not first["writes"]
            both = send("笔记本换最便宜的 i7 或更高配置")
            assert both["preview"]["total_cents"] == 4255 and not both["writes"]
            assert [r["delta_cents"] for r in both["preview"]["lines"]] == [4205, 50]
            single = send("电脑先不换了")
            assert single["preview"]["total_cents"] == 4205 and not single["writes"]
            stale = dict(version=both["preview"]["version"], confirmed=True)
            assert post("confirm", stale, 409)["code"] == "stale"
            assert not send("确认提交")["writes"]
            post("confirm", dict(version=single["preview"]["version"], confirmed=False), 422)
            assert not post(
                "preview", dict(order_id="#W5838674", pressures=[8], payment="gift_card")
            )["preview"]["can_confirm"]
            print(
                "PASS  verify, ownership, multi-turn 4205 -> 4255 -> 4205 cents, revoke, no match"
            )
            for fault in ("stockout", "low_balance", None):
                post("reset")
                plan = send("咖啡机换 8、9、7 bar，笔记本换最便宜的 i7 或更高，用礼品卡")
                assert plan["preview"]["can_confirm"] and plan["writes"] == 0
                approval = dict(version=plan["preview"]["version"], confirmed=True)
                if fault:
                    post("simulate", dict(action=fault))
                    assert post("confirm", approval, 409)["code"] == "changed"
                    assert not request(base + path)["writes"]
                    print("PASS ", fault, "blocked, zero writes")
            with ThreadPoolExecutor(12) as pool:
                responses = list(pool.map(lambda _: post("confirm", approval), range(12)))
            receipt = responses[0]["receipt"]
            assert all(r["writes"] == 1 and r["receipt"] == receipt for r in responses)
            assert receipt["total_cents"] == 4255 and len(receipt["lines"]) == 2
            assert responses[0]["order"]["status"] == "exchange requested"
            post("confirm", stale, 409)
        with closing(sqlite3.connect(Path(tmp) / "demo.db")) as db:
            assert db.execute("SELECT COUNT(*) FROM exchanges").fetchone()[0] == 1
            events = [json.loads(row[0]) for row in db.execute("SELECT event FROM trace")]
            assert sum(e["writes"] for e in events) == 1
            assert sum(e["retry"] for e in events) == 11
        with start(tmp) as base:
            assert request(base + path)["receipt"] == receipt
        print("PASS  12 concurrent confirmations, 1 SQLite receipt, 11 replays, restart preserved")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    run()
