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

from . import service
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


class Simulation(Payload):
    action: Literal["stockout", "low_balance", "restore"]


def create_app(path=None, model=None):
    store = Store(path or os.getenv("RETAIL_DB") or ROOT / "var/retail.sqlite3")
    if model is None:
        model = Interpreter.configured()
    mode = getattr(model, "mode", "veadk") if model else "offline"
    app = FastAPI(title="一单多件换货 · 本地模拟", version="1.0.0")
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
        return {"status": "ok", "mode": mode}

    @app.post("/test")
    def probe(body: Probe):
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
    def new_session():
        return store.create()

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

    @app.post(SESSION + "/message")
    def chat(sid: str, body: Chat):
        if model is None:

            def respond(s, _):
                service.require_open(s)
                service.message(s, body.text, parse(body.text, s["preferences"], s["focus"]))

            return store.change(
                sid, "message", respond, metrics={"engine": "rules", "model_calls": 0}
            )
        started = perf_counter()
        state = store.get(sid)
        service.require_open(state)
        rid = uuid4().hex
        failed = False
        try:
            edit, usage = model(body.text, state["preferences"], state["focus"], rid)
        except (ValueError, OSError, TimeoutError):
            edit, usage, failed = Edit(action="clarify"), {"error": "provider_error"}, True
        metrics = dict(engine=mode, model_ms=round((perf_counter() - started) * 1000, 2), **usage)
        return store.change(
            sid,
            "message",
            lambda s, _: service.message(s, body.text, edit, failed),
            metrics=metrics,
            expected=state["revision"],
            started=started,
            request_id=rid,
        )

    @app.post(SESSION + "/confirm")
    def confirm(sid: str, body: Approval):
        return store.change(sid, "confirm", lambda s, rid: service.confirm(s, body.version, rid))

    @app.post(SESSION + "/simulate")
    def simulate(sid: str, body: Simulation):
        return store.change(
            sid,
            "simulate",
            lambda s, _: service.simulate(s, body.action),
            metrics={"action": body.action},
        )

    @app.post(SESSION + "/reset")
    def reset(sid: str):
        return store.change(sid, "reset", lambda s, _: service.reset(s))

    return app


app = create_app()
