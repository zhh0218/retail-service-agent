"""Durable, bounded plan execution. Each claim and completed observation is its own transaction."""

from time import perf_counter, time
from uuid import uuid4

from . import read_tools
from .pricing import describe
from .service import Problem, require_open, speak

LIMITS = dict(
    steps=12, calls=14, retries=1, active_ms=45000, timeout_ms=8000, generated_per_call=32
)
TERMINAL = {"awaiting_confirmation", "clarify", "changed", "budget", "handoff", "confirmed"}


def start(state):
    state["plan"] = dict(
        run_id=uuid4().hex,
        version=state["version"],
        limits=LIMITS.copy(),
        facts={},
        status="running",
        reason="new",
        steps=[],
        calls=0,
        active_ms=0,
        retries=0,
        lease=None,
        prompt_tokens=0,
        completion_tokens=0,
    )


def require_run(state, run_id):
    require_open(state)
    run = state.get("plan")
    if not run or run["run_id"] != run_id or run["version"] != state["version"] or state["blocks"]:
        raise Problem(409, "stale_plan", "原计划已失效，请按最新条件重新查询。")
    return run


def exhausted(run):
    limits = run["limits"]
    return (
        run["calls"] >= limits["calls"]
        or run["active_ms"] >= limits["active_ms"]
        or len(run["steps"]) >= limits["steps"]
    )


def finish(state, status, reason):
    state["plan"].update(status=status, reason=reason, lease=None)
    if status == "budget":
        speak(state, "查询已达计划预算，未提交。请缩小本次查询范围或转人工。")
    elif status == "paused":
        speak(state, "查询已暂停，已保存查得的结果。可以恢复查询或修改条件。")


def control(state, run_id, action):
    run = require_run(state, run_id)
    if run["status"] in TERMINAL:
        raise Problem(409, "finished", "查询已结束，请查看结果。")
    if action == "stop":
        return finish(state, "paused", "user_stop")
    if run["lease"] and run["lease"]["expires"] > time():
        raise Problem(409, "busy", "上一步仍在执行。")
    if exhausted(run):
        return finish(state, "budget", "limit")
    run.update(status="running", reason="resumed", lease=None)


def claim(state, run_id, rid):
    run = require_run(state, run_id)
    if run["status"] != "running":
        raise Problem(409, "inactive", "计划未在运行。")
    if run["lease"]:
        raise Problem(409, "busy", "本步骤已领取。若进程意外退出，可在租约超时后恢复。")
    if exhausted(run):
        return finish(state, "budget", "limit")
    limits = run["limits"]
    reserve = min(limits["timeout_ms"], limits["active_ms"] - run["active_ms"])
    # Charge a full timeout up front, so a crash or stop can never reset the allowance.
    run["active_ms"] += reserve
    run["calls"] += 1
    run["lease"] = dict(id=rid, reserve=reserve, expires=time() + reserve / 1000 + 1)


def complete(state, run_id, rid, choices, choice, metrics):
    run = require_run(state, run_id)
    if (run["lease"] or {}).get("id") != rid or run["status"] != "running":
        raise Problem(409, "cancelled", "迟到结果已丢弃。")
    reserve = run["lease"]["reserve"]
    run["lease"] = None
    run["active_ms"] += min(reserve, metrics["model_ms"]) - reserve
    for key in ("prompt_tokens", "completion_tokens"):
        run[key] += metrics.get(key) or 0
    if metrics["model_ms"] > reserve:
        metrics["error"] = "timeout"
    if "error" in metrics:
        if exhausted(run):
            finish(state, "budget", "limit")
        elif run["retries"] < run["limits"]["retries"]:
            run["retries"] += 1
            metrics["will_retry"] = True
            run["reason"] = "retry"
        else:
            finish(state, "paused", metrics["error"])
    else:
        then = perf_counter()
        result = read_tools.execute(state, choice, choices[choice])
        tool_ms = round((perf_counter() - then) * 1000, 3)
        run["active_ms"] += tool_ms
        step = dict(
            tool=choice,
            arguments=choices[choice],
            output=result,
            tool_ms=tool_ms,
            request_id=rid,
            attempt=run["calls"],
            model_ms=metrics["model_ms"],
        )
        metrics.update(step=step, tool_calls=1)
        run["steps"].append(step)
        run["reason"] = result["status"]
        if run["active_ms"] > run["limits"]["active_ms"]:
            finish(state, "budget", "limit")
        elif choice == "quote":
            if result["status"] == "changed":
                finish(state, "changed", "quote_changed")
                speak(state, "条件已变化。请重新查询。")
            else:
                state["preview"] = result["preview"]
                speak(state, describe(state["preview"]))
                finish(
                    state,
                    "awaiting_confirmation" if state["preview"]["can_confirm"] else "clarify",
                    result["status"],
                )
        elif choice == "handoff":
            state["handoff"] = True
            finish(state, "handoff", "ambiguous")
            speak(state, result["reason"])
        elif exhausted(run):
            finish(state, "budget", "limit")
    metrics["stop_reason"] = run["reason"]
    metrics["plan_status"] = run["status"]


def advance(store, sid, run_id, decide, auto=False):
    """Network requests always run outside the SQLite write transaction."""
    while True:
        rid = uuid4().hex
        state = store.change(
            sid,
            "plan_claim",
            lambda s, _: claim(s, run_id, rid),
            metrics={"run_id": run_id, "decision_id": rid},
        )
        run = state["plan"]
        if run["status"] != "running":
            return state
        choices = read_tools.offered(state)
        context = read_tools.context(state, choices)
        started = perf_counter()
        metrics = dict(
            engine="openai",
            model=getattr(decide, "model", "custom"),
            run_id=run_id,
            model_calls=1,
            attempt=run["calls"],
            allowed=list(choices),
            tool_calls=0,
        )
        choice = None
        try:
            choice, usage = decide(context, rid, run["lease"]["reserve"] / 1000)
            metrics.update(usage)
            if not isinstance(choice, str) or choice not in choices:
                metrics["error"] = (
                    "duplicate"
                    if any(i["tool"] == choice for i in run["steps"])
                    else "invalid_choice"
                )
        except TimeoutError:
            metrics["error"] = "timeout"
        except (ValueError, OSError):
            metrics["error"] = "provider_error"
        metrics["model_ms"] = round((perf_counter() - started) * 1000, 2)
        state = store.change(
            sid,
            "plan_step",
            lambda s, _: complete(s, run_id, rid, choices, choice, metrics),
            metrics=metrics,
            request_id=rid,
            started=started,
        )
        if state["plan"]["status"] != "running" or not (auto or metrics.get("will_retry")):
            return state
