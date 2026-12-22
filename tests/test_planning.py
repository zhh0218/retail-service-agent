from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from retail import planning
from retail.api import create_app
from retail.dialogue import Edit
from scripts.cost import report


class Decisions:
    model = "test-planner"

    def __init__(self, *steps):
        self.script = list(steps)
        self.seen = []

    def __call__(self, context, rid, timeout):
        self.seen.append(context)
        assert timeout <= 8 and rid
        item = self.script.pop(0) if self.script else next(iter(context["allowed"]))
        if isinstance(item, Exception):
            raise item
        return item, dict(prompt_tokens=29, completion_tokens=5)


def setup(db, planner, model=None):
    c = TestClient(create_app(db, model=model, planner=planner))
    url = "/api/sessions/" + c.post("/api/sessions").json()["session_id"]
    c.post(
        url + "/verify", json={"first_name": "Ivan", "last_name": "Hernandez", "zip": "92133"}
    ).raise_for_status()
    return c, url


def begin(c, url, auto=True, text="咖啡机要8bar，没有就9bar，最便宜的i7笔记本，用礼品卡"):
    return (
        c.post(url + "/message", json=dict(text=text, strategy="agent", auto=auto))
        .raise_for_status()
        .json()
    )


def test_decisions_follow_observations(tmp_path):
    dec = Decisions("payment", "order", "coffee", "laptop", "coffee", "quote")
    c, url = setup(tmp_path / "test.db", dec)
    state = begin(c, url)
    assert state["writes"] == 0 and state["preview"]["total_cents"] == 4255
    assert state["plan"]["status"] == "awaiting_confirmation"
    assert dec.seen[2]["allowed"]["coffee"]["pressure"] == 8
    assert dec.seen[3]["missing_pressures"] == [8]
    assert dec.seen[4]["allowed"]["coffee"]["pressure"] == 9
    assert "Ivan" not in str(dec.seen) and "#W" not in str(dec.seen)
    assert all("confirm" not in a["allowed"] for a in dec.seen)
    steps = state["plan"]["steps"]
    assert (
        steps[2]["output"]["status"] == "missing" and steps[-1]["arguments"]["amount_cents"] == 4255
    )
    assert len({s["request_id"] for s in steps}) == len(steps)
    assert report(state["events"], 0, 0)["reported_prompt_tokens"] == 174
    assert (
        c.post(url + "/confirm", json={"version": state["version"], "confirmed": False}).status_code
        == 422
    )
    final = c.post(url + "/confirm", json={"version": state["version"], "confirmed": True}).json()
    assert final["writes"] == 1 and final["plan"]["status"] == "confirmed"


def test_balance_never_changes_card_without_consent(tmp_path):
    dec = Decisions()
    c, url = setup(tmp_path / "test.db", dec)
    c.post(url + "/simulate", json={"action": "low_balance"}).raise_for_status()
    state = begin(c, url)
    assert state["plan"]["status"] == "clarify"
    assert "alternatives" in state["plan"]["facts"]
    assert state["preferences"]["payment"] == "gift_card" and not state["preview"]["can_confirm"]
    next_state = begin(c, url, text="换成信用卡")
    assert next_state["preview"]["can_confirm"] and not next_state["writes"]
    assert next_state["version"] > state["version"]


def test_timeout_resume_after_restart_and_cancel(tmp_path):
    dec = Decisions("order", TimeoutError(), TimeoutError())
    db = tmp_path / "db"
    c, url = setup(db, dec)
    state = begin(c, url)
    command = {"run_id": state["plan"]["run_id"]}
    assert state["plan"]["status"] == "paused" and state["plan"]["reason"] == "timeout"
    assert len(state["plan"]["steps"]) == 1 and state["plan"]["retries"] == 1
    c = TestClient(create_app(db, planner=dec))
    restored = c.post(url + "/plan/resume", json={**command, "auto": True}).json()
    assert restored["preview"]["can_confirm"]
    assert [s["tool"] for s in restored["plan"]["steps"]].count("order") == 1
    state = begin(c, url, False)
    command = {"run_id": state["plan"]["run_id"]}
    assert c.post(url + "/plan/stop", json=command).json()["plan"]["status"] == "paused"
    assert c.post(url + "/plan/step", json=command).status_code == 409
    assert c.post(url + "/plan/resume", json=command).json()["plan"]["status"] == "running"
    changed = begin(c, url, text="电脑先不换了")
    assert changed["preview"]["total_cents"] == 4205
    assert c.post(url + "/plan/step", json=command).status_code == 409


@pytest.mark.parametrize("bad", ["order", "confirm", "exchange_delivered_order_items"])
def test_disallowed_or_duplicate_selection_does_not_run(tmp_path, bad):
    c, url = setup(tmp_path / "test.db", Decisions("order", bad, bad))
    state = begin(c, url)
    assert state["plan"]["status"] == "paused"
    assert len(state["plan"]["steps"]) == 1 and not state["writes"] and not state["preview"]
    assert state["plan"]["calls"] == 3 and state["plan"]["retries"] == 1


@pytest.mark.parametrize("limit", ["calls", "steps"])
def test_lifetime_budget(tmp_path, monkeypatch, limit):
    monkeypatch.setitem(planning.LIMITS, limit, 2)
    c, url = setup(tmp_path / "test.db", Decisions())
    state = begin(c, url)
    assert state["plan"]["status"] == "budget" and not state["preview"]
    assert c.post(url + "/plan/resume", json={"run_id": state["plan"]["run_id"]}).status_code == 409


def test_concurrent_cancel_and_stale_worker(tmp_path):
    started, finish = Event(), Event()

    def decide(*args):
        started.set()
        assert finish.wait(5)
        return Decisions()(*args)

    c, url = setup(tmp_path / "test.db", decide)
    state = begin(c, url, False)
    cmd = dict(run_id=state["plan"]["run_id"])
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.post, url + "/plan/step", json=cmd)
        assert started.wait(3)
        assert c.post(url + "/plan/step", json=cmd).json()["code"] == "busy"
        assert c.post(url + "/plan/stop", json=cmd).json()["plan"]["status"] == "paused"
        finish.set()
        assert pending.result().json()["code"] == "cancelled"
    state = c.get(url).json()
    assert not state["plan"]["steps"] and not state["preview"]


def test_model_in_flight_revokes_old_confirmation(tmp_path):
    started, finish = Event(), Event()

    def model(*args):
        started.set()
        assert finish.wait(5)
        return Edit(min_cpu=7), {"model_calls": 1}

    model.mode = "openai"
    c, url = setup(tmp_path / "db", Decisions(), model)
    old = c.post(
        url + "/preview", json={"order_id": "#W5838674", "min_cpu": 7, "payment": "gift_card"}
    ).json()
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.post, url + "/message", json={"text": "换最便宜的i9笔记本"})
        assert started.wait(3)
        assert (
            c.post(
                url + "/confirm", json={"version": old["version"], "confirmed": True}
            ).status_code
            == 409
        )
        finish.set()
        response = pending.result()
        assert (
            response.status_code == 200
            and response.json()["blocks"]
            and not response.json()["preview"]
        )
