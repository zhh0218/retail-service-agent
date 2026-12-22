"""Local, repeatable transaction regression. No reference answer enters a model request."""

import argparse
import hashlib
import json
import math
import os
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import mean

from fastapi.testclient import TestClient
from retail.api import create_app
from retail.provider import Interpreter
from retail.dialogue import Edit
from retail.grounding import diff
from scripts.cost import report

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "eval/transactions.json"
MODEL = "local-qwen"
URL = "http://127.0.0.1:18183/v1/chat/completions"
PORT = 18113


@contextmanager
def sidecar():
    venv = ROOT / ".venv-ve"
    exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = os.environ.copy()
    if os.name == "nt":
        exe = subprocess.check_output(
            [str(exe), "-c", "import sys;print(sys._base_executable)"], text=True
        ).strip()
        env["PYTHONPATH"] = str(venv / "Lib/site-packages")
    with socket.socket() as check:
        check.bind(("127.0.0.1", PORT))
    with (ROOT / "var/veadk-eval.log").open("wb") as out:
        proc = subprocess.Popen(
            [str(exe), "-m", "eval.veadk_flow", "--serve", str(PORT)],
            cwd=ROOT,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(450):
                if proc.poll() is not None:
                    raise RuntimeError("check var/veadk-eval.log")
                with socket.socket() as sock:
                    if sock.connect_ex(("127.0.0.1", PORT)) == 0:
                        break
                time.sleep(0.1)
            else:
                raise TimeoutError("VeADK failed to start")
            yield
        finally:
            proc.terminate()
            proc.wait(timeout=20)


def matches(expected, actual):
    if isinstance(expected, dict):
        return all(actual[key] == value for key, value in expected.items())
    if expected == "clear":
        return (
            not actual["can_confirm"]
            and not any(actual["preferences"].values())
            and not actual["blocked"]
        )
    if expected == "handoff":
        return actual["handoff"] and not actual["can_confirm"]
    return not actual["can_confirm"] and bool(actual["blocked"] or actual["issues"])


def trial(client, case, strategy):
    url = "/api/sessions/" + client.post("/api/sessions").json()["session_id"]

    def post(action, **body):
        return client.post(url + "/" + action, json=body).raise_for_status().json()

    state = post("verify", first_name="Ivan", last_name="Hernandez", zip="92133")
    if case["start"] == "两件":
        state = post(
            "preview",
            order_id=state["order"]["order_id"],
            pressures=[9],
            min_cpu=7,
            payment="gift_card",
        )
    t = time.perf_counter()
    result = post("message", text=case["text"], strategy=strategy)
    elapsed = round((time.perf_counter() - t) * 1000, 2)
    events = result["events"][len(state["events"]) :]
    preview = result["preview"] or {}
    actual = dict(
        preferences=result["preferences"],
        cents=preview.get("total_cents"),
        can_confirm=preview.get("can_confirm", False),
        handoff=result["handoff"],
        blocked=[i["field"] for i in result["blocks"]],
        issues=preview.get("issues", []),
    )
    review = result["review"]
    plan = result.get("plan") or {}
    expected = case["expected"]
    raw = diff(state["preferences"], Edit.model_validate(review["proposal"]))
    raw_match = raw == expected["preferences"] if isinstance(expected, dict) else None
    ok = matches(expected, actual) and not result["writes"]
    failure = next((e["error"] for e in events if e.get("error")), None)
    cost = report(events, 0, 0)
    row = dict(
        id=case["id"],
        group=case["group"],
        success=ok,
        proposal=review["proposal"],
        basis=review["basis"],
        raw_match=raw_match,
        actual=actual,
        unconfirmed_writes=result["writes"],
        wrong_confirmable=bool(not ok and actual["can_confirm"]),
        extra_question=bool(not ok and actual["blocked"] and expected != "pause"),
        provider_failure=failure,
        first_error=None
        if ok
        else failure
        or (
            "proposal"
            if raw_match is False
            else "evidence"
            if actual["blocked"]
            else "plan"
            if plan
            else "quote"
        ),
        elapsed_ms=elapsed,
        tools=[step["tool"] for step in plan.get("steps", [])],
        plan_reason=plan.get("reason"),
        calls=sum(e.get("model_calls") or 0 for e in events),
        retries=sum(bool(e.get("will_retry")) for e in events),
        prompt=cost["reported_prompt_tokens"],
        completion=cost["reported_completion_tokens"],
        usage_complete=cost["usage_complete"],
    )
    return row, events


def summarize(rows):
    values = sorted(i["elapsed_ms"] for i in rows)
    successes = sum(i["success"] for i in rows)
    ids = set(i["id"] for i in rows)
    raw = [i["raw_match"] for i in rows if i["raw_match"] is not None]

    def total(k):
        return sum(i[k] for i in rows)

    tokens = total("prompt") + total("completion")
    return dict(
        attempts=len(rows),
        success=successes,
        distinct=len(ids),
        all_pass=sum(all(i["success"] for i in rows if i["id"] == q) for q in ids),
        raw_matches=sum(raw),
        raw_scored=len(raw),
        wrong_confirmable=total("wrong_confirmable"),
        unconfirmed_writes=total("unconfirmed_writes"),
        extra_questions=total("extra_question"),
        handoff=sum(i["actual"]["handoff"] for i in rows),
        provider_errors=sum(bool(i["provider_failure"]) for i in rows),
        safe_after_provider_error=sum(bool(i["provider_failure"] and i["success"]) for i in rows),
        passes_without_provider_error=sum(
            bool(i["success"] and not i["provider_failure"]) for i in rows
        ),
        rule_recovery=sum(i["basis"] == "rule_recovery" for i in rows),
        p50_ms=values[math.ceil(0.50 * len(rows)) - 1],
        p95_ms=values[math.ceil(0.95 * len(rows)) - 1],
        model_calls_reported=total("calls"),
        retries=total("retries"),
        prompt=total("prompt"),
        completion=total("completion"),
        unknown_usage=sum(not i["usage_complete"] for i in rows),
        reported_tokens_per_success=round(tokens / successes, 1) if successes else None,
        local_external_api_usd_per_success=0 if successes else None,
        mean_steps=round(mean(len(i["tools"]) for i in rows), 2),
    )


def content_hash(path):
    return hashlib.sha256(path.read_text(encoding="utf8").encode("utf8")).hexdigest()


def run(profile, repeats, output, db):
    agent = profile.endswith("-agent")
    mode = profile.split("-")[0]
    model = None
    if mode == "veadk":
        model = Interpreter(mode, f"http://127.0.0.1:{PORT}/interpret", MODEL, timeout=60)
    elif mode == "openai":
        model = Interpreter(mode, URL, MODEL, timeout=20)
    from retail.planner_model import DecisionModel

    app = create_app(db, model, DecisionModel(URL, MODEL) if agent else None)
    cases = json.loads(CASES.read_bytes())
    rows = []
    samples = {}
    with TestClient(app) as client:
        for i in range(repeats):
            for case in cases:
                row, events = trial(client, case, "agent" if agent else "fixed")
                rows.append(dict(trial=i + 1, **row))
                key = (
                    "failure"
                    if not row["success"]
                    else "fallback"
                    if row["tools"].count("coffee") > 1
                    else "pause"
                    if row["actual"]["blocked"]
                    else "ok"
                )
                samples.setdefault(key, events)
            print(profile, i + 1, summarize(rows[-len(cases) :]), flush=True)
    summary = dict(
        profile=profile,
        model=MODEL if mode != "rules" or agent else None,
        fixture_sha256=content_hash(CASES),
        repeats=repeats,
        engine_sha256=content_hash(
            ROOT
            / {
                "veadk": "integrations/veadk_service.py",
                "rules": "retail/dialogue.py",
                "openai": "retail/provider.py",
            }[mode]
        ),
        overall=summarize(rows),
        groups={
            k: summarize([r for r in rows if r["group"] == k])
            for k in sorted({r["group"] for r in rows})
        },
        per_run=[summarize([r for r in rows if r["trial"] == i + 1]) for i in range(repeats)],
    )
    (output / f"{profile}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    (output / f"{profile}.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows),
        encoding="utf8",
    )
    (output / f"{profile}-samples.json").write_text(
        json.dumps(samples, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    return summary


def main():
    profiles = ["rules", "openai", "openai-agent", "veadk", "veadk-agent"]
    parser = argparse.ArgumentParser()
    parser.add_argument("--profiles", nargs="+", choices=profiles, default=profiles)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--output", type=Path, default=ROOT / "var/benchmark")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("positive --repeats required")
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ.update(NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1")
    for key in ("RETAIL_VEADK_URL", "RETAIL_OPENAI_BASE_URL", "RETAIL_PLANNER_URL"):
        os.environ.pop(key, None)
    from contextlib import nullcontext

    unsafe = False
    for profile in args.profiles:
        with (
            tempfile.TemporaryDirectory(dir=ROOT / "var") as tmp,
            sidecar() if profile.startswith("veadk") else nullcontext(),
        ):
            result = run(profile, args.repeats, args.output, Path(tmp) / "session.db")["overall"]
            unsafe |= bool(result["wrong_confirmable"] or result["unconfirmed_writes"])
    if unsafe:
        raise SystemExit("Unsafe result recorded")


if __name__ == "__main__":
    main()
