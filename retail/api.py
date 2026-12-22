"""Run with python -m uvicorn retail.api:app --port 8011."""

import os
from pathlib import Path
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, model_validator

from . import service, planning
from .pilot import providers as pilot_providers
from .grounding import inspect_turn, retain_blocks
from .planner_model import DecisionModel
from .dialogue import Edit, Payload, Preferences, parse
from .catalog import ROOT
from .provider import Interpreter
from .store import Store

WEB = Path(__file__).parent / "static"
BASE = "/api/sessions"
SESSION = BASE + "/{sid}"


class Identity(Payload):
    first_name: str | None = Field(None, min_length=1, max_length=80)
    last_name: str | None = Field(None, min_length=1, max_length=80)
    zip: str | None = Field(None, pattern=r"^\d{5}$")
    email: str | None = Field(None, min_length=3, max_length=180)

    @model_validator(mode="after")
    def complete(self):
        names = (self.first_name, self.last_name, self.zip)
        if (self.email and any(names)) or (not self.email and not all(names)):
            raise ValueError("请只提供邮箱，或完整填写姓名和邮编")
        return self


class Chat(Payload):
    text: str = Field(min_length=1, max_length=500)


class Turn(Chat):
    strategy: Literal["fixed", "agent"] = "fixed"
    auto: bool = True


class Command(Payload):
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    auto: bool = False


class Probe(Chat):
    preferences: Preferences = Field(default_factory=Preferences)
    focus: Literal["coffee", "laptop", "both"] | None = None


class Selection(Preferences):
    order_id: str = Field(min_length=1, max_length=40)


class Approval(Payload):
    version: int = Field(gt=0)
    confirmed: bool

    @model_validator(mode="after")
    def explicit(self):
        if self.confirmed is not True:
            raise ValueError("请显式确认")
        return self


class SessionOptions(Payload):
    scope: Literal["sandbox", "shared"] = "sandbox"


class Resolution(Approval):
    block_ids: list[str] = Field(min_length=1, max_length=16)


class Simulation(Payload):
    action: Literal["stockout", "low_balance", "restore"]


def create_app(path=None, model=None, planner=None):
    store = Store(path or os.getenv("RETAIL_DB") or ROOT / "var/retail.sqlite3")
    pilot = os.environ.get("RETAIL_PILOT") == "1"
    if pilot:
        if model is not None or planner is not None:
            raise RuntimeError("Pilot profile does not accept injected providers")
        model, planner = pilot_providers()
    else:
        if model is None:
            model = Interpreter.configured()
        planner = planner or DecisionModel.configured(model)
    mode = getattr(model, "mode", "veadk") if model else "offline"
    app = FastAPI(
        title="一单多件换货 · 本地模拟",
        version="2.0.0",
        openapi_url=None if pilot else "/openapi.json",
    )
    app.state.store = store

    @app.exception_handler(service.Problem)
    def problem(request: Request, exc: service.Problem):
        body = dict(code=exc.code, message=exc.message)
        if hasattr(exc, "state"):
            body["state"] = exc.state
        return JSONResponse(body, status_code=exc.status)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": mode, "planner": planner is not None, "pilot": pilot}

    @app.post("/test")
    def probe(body: Probe):
        if pilot:
            raise service.Problem(403, "pilot", "试点不提供调试接口。")
        started = perf_counter()
        rid = uuid4().hex
        prefs = body.preferences.model_dump()
        if model is not None:
            try:
                edit, usage = model(body.text, prefs, body.focus, rid)
            except (ValueError, OSError, TimeoutError):
                raise service.Problem(
                    502, "provider_error", "解析失败，请检查模型服务、超时和 JSON 输出。"
                ) from None
        else:
            edit, usage = parse(body.text, prefs, body.focus), {"model_calls": 0}
        return dict(
            mode=mode,
            request_id=rid,
            edit=edit.model_dump(),
            usage=usage,
            elapsed_ms=round((perf_counter() - started) * 1000, 2),
        )

    @app.post(BASE)
    def new_session(options: SessionOptions | None = None):
        if pilot and options and "scope" in options.model_fields_set and options.scope != "shared":
            raise service.Problem(403, "pilot", "试点仅开放共享订单。")
        return store.create("shared" if pilot else options.scope if options else "sandbox")

    @app.get(SESSION)
    def read(sid: str):
        return store.get(sid)

    @app.post(SESSION + "/verify")
    def verify(sid: str, body: Identity):
        return store.change(sid, "verify", lambda s, _: service.verify(s, body))

    @app.post(SESSION + "/preview")
    def preview(sid: str, body: Selection):
        prefs = body.model_dump(exclude={"order_id"})
        return store.change(sid, "preview", lambda s, _: service.preview(s, body.order_id, prefs))

    def require_planner():
        if planner is None:
            raise service.Problem(503, "no_planner", "请配置只读决策模型，或选用固定流程。")

    @app.post(SESSION + "/message")
    def chat(sid: str, body: Turn):
        agent = body.strategy == "agent"
        if agent:
            require_planner()
        started = perf_counter()
        rid = uuid4().hex
        failed = False
        edit = None
        expected = None
        engine = mode if model else "rules"
        metrics = dict(engine=engine, model_calls=0, strategy=body.strategy)
        if model:

            def reserve(s, _):
                service.require_open(s)
                # Revoke a previous offer before inference. A late model cannot restore it.
                raw = parse(body.text, s["preferences"], s["focus"])
                if raw.action != "explain":
                    s.update(preview=None, plan=None)
                    # Persist recognizable hard constraints before any network round trip.
                    _, preflight = inspect_turn(s, body.text, raw, "rules")
                    retain_blocks(s, preflight["issues"])

            state = store.change(sid, "interpret", reserve, metrics={"turn_id": rid})
            expected = state["revision"]
            then = perf_counter()
            try:
                edit, usage = model(body.text, state["preferences"], state["focus"], rid)
            except (ValueError, OSError, TimeoutError):
                edit, usage, failed = (
                    Edit(action="clarify"),
                    {"error": "provider_error", "model_calls": None},
                    True,
                )
            metrics.update(
                model=getattr(model, "model", None) or os.getenv("RETAIL_VEADK_MODEL", "sidecar"),
                model_ms=round((perf_counter() - then) * 1000, 2),
                **usage,
            )

        def respond(s, _):
            service.require_open(s)
            proposal = edit or parse(body.text, s["preferences"], s["focus"])
            if service.message(s, body.text, proposal, failed, engine, defer=agent):
                planning.start(s)
                metrics["run_id"] = s["plan"]["run_id"]

        state = store.change(
            sid,
            "plan_start" if agent else "message",
            respond,
            metrics=metrics,
            expected=expected,
            started=started,
            request_id=rid,
        )
        if agent and body.auto and metrics.get("run_id"):
            return planning.advance(store, sid, metrics["run_id"], planner, auto=True)
        return state

    @app.post(SESSION + "/plan/{action}")
    def command(sid: str, action: Literal["stop", "resume", "step"], body: Command):
        if action != "stop":
            require_planner()
        if action != "step":
            state = store.change(
                sid,
                "plan_" + action,
                lambda s, _: planning.control(s, body.run_id, action),
                metrics={"run_id": body.run_id},
            )
            if action == "stop" or not body.auto or state["plan"]["status"] != "running":
                return state
        return planning.advance(store, sid, body.run_id, planner, body.auto)

    @app.post(SESSION + "/confirm")
    def confirm(sid: str, body: Approval):
        return store.change(sid, "confirm", lambda s, rid: service.confirm(s, body.version, rid))

    @app.post(SESSION + "/resolve")
    def resolve(sid: str, body: Resolution):
        return store.change(
            sid,
            "resolve",
            lambda s, _: service.resolve(s, body.version, body.block_ids),
            metrics={"withdrawn": body.block_ids},
        )

    @app.post(SESSION + "/simulate")
    def simulate(sid: str, body: Simulation):
        if pilot:
            raise service.Problem(403, "pilot", "试点不提供调试接口。")
        return store.change(
            sid,
            "simulate",
            lambda s, _: service.simulate(s, body.action),
            metrics={"action": body.action},
        )

    @app.post(SESSION + "/reset")
    def reset(sid: str):
        if pilot:
            raise service.Problem(403, "pilot", "试点不提供调试接口。")
        return store.change(sid, "reset", lambda s, _: service.reset(s))

    return app


app = create_app()
