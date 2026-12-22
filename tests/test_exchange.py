import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from retail.api import create_app
from retail.catalog import DATA
from retail.pricing import cents, quote

IDENTITY = {"first_name": "Ivan", "last_name": "Hernandez", "zip": "92133"}
FULL = "咖啡机还是要 1.5 升胶囊款，压力先找 8 bar，没有就看 9、7。笔记本帮我换成最便宜的 i7 或更高配置。要补钱就先用礼品卡。"
ORDER = "#W5838674"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "db.sqlite"))


def setup_session(client):
    url = "/api/sessions/" + client.post("/api/sessions").json()["session_id"]
    client.post(url + "/verify", json=IDENTITY).raise_for_status()
    return url


@pytest.fixture
def session(client):
    return setup_session(client)


def say(client, session, text):
    return client.post(session + "/message", json={"text": text}).raise_for_status().json()


def confirm(client, session, version):
    return client.post(session + "/confirm", json=dict(version=version, confirmed=True))


def test_boundaries(client):
    state = client.post("/api/sessions").json()
    assert not state["verified"] and state["order"] is None and not state["payments"]
    url = "/api/sessions/" + state["session_id"]
    for path, body in [
        ("message", {"text": FULL}),
        ("confirm", dict(version=1, confirmed=True)),
        ("preview", dict(order_id=ORDER, min_cpu=7)),
        ("reset", {}),
        ("simulate", {"action": "restore"}),
    ]:
        assert client.post(url + "/" + path, json=body).status_code == 403
    for creds in (dict(IDENTITY, zip="10001"), {"email": "another@example.com"}):
        result = client.post(url + "/verify", json=creds)
        assert result.status_code == 403 and "state" not in result.json()
    assert client.post(url + "/verify", json={"first_name": "Ivan"}).status_code == 422
    assert client.post(url + "/verify", json={"email": "ivan.hernandez1120@example.com"}).json()[
        "verified"
    ]
    assert client.post(url + "/preview", json=dict(order_id="#W0000", min_cpu=7)).status_code == 403
    assert client.get("/api/sessions/no-such-session").status_code == 404


def test_multiturn_and_change(client, session):
    before = client.get(session).json()
    first = say(client, session, "咖啡机要换 8 bar，没有就看9、7。用礼品卡。")
    both = say(client, session, "笔记本换成最便宜的 i7 以上")
    plan = both["preview"]
    assert first["preview"]["total_cents"] == 4205
    assert plan["total_cents"] == 4255 and plan["can_confirm"]
    assert [(r["old_item_id"], r["new_item_id"], r["delta_cents"]) for r in plan["lines"]] == [
        ("7441167885", "3815173328", 4205),
        ("3478699712", "6017636844", 50),
    ]
    assert "8 bar" in plan["lines"][0]["reason"]
    assert plan["payment_method_id"] == "gift_card_9368765"
    after = say(client, session, "电脑先不换了")
    assert after["preview"]["total_cents"] == 4205
    assert after["preview"]["version"] > plan["version"]
    assert before["order"] == first["order"] == both["order"] == after["order"]
    assert after["writes"] == 0
    blocked = confirm(client, session, plan["version"])
    assert blocked.status_code == 409 and blocked.json()["code"] == "stale"
    assert blocked.json()["state"]["order"] == before["order"]


@pytest.mark.parametrize(
    "text",
    ["都不换了", "转人工", "先退款", "暂停一下", "我再想想", "不要礼品卡", "内存必须是 64GB"],
)
def test_text_revokes_old_offer(client, session, text):
    plan = say(client, session, FULL)["preview"]
    assert say(client, session, text)["preview"] is None
    assert confirm(client, session, plan["version"]).status_code == 409
    assert client.get(session).json()["writes"] == 0


def test_input_confirmation_is_strict(client, session):
    version = say(client, session, FULL)["version"]
    for text in ("确认提交", "好的", "yes"):
        assert say(client, session, text)["writes"] == 0
    for body in (
        {"version": version},
        {"version": version, "confirmed": False},
        {"version": version, "confirmed": 1},
        {"version": version, "confirmed": "true"},
        {"version": True, "confirmed": True},
        {"version": version, "confirmed": True, "total_cents": 1},
    ):
        assert client.post(session + "/confirm", json=body).status_code == 422
    assert client.get(session).json()["writes"] == 0


def test_prices_follow_live_catalog():
    db = deepcopy(DATA)
    prefs = {"pressures": [8, 7, 9], "min_cpu": 7, "payment": "gift_card"}
    products = db["products"]
    coffee = products["4354588079"]["variants"]
    coffee["custom"] = {
        **coffee["3815173328"],
        "item_id": "custom",
        "options": {**coffee["3815173328"]["options"], "pressure": "7 bar"},
        "price": 2880.09,
    }
    laptops = products["4760268021"]["variants"]
    laptops["2913673670"]["price"] = 2200.01
    plan = quote(db["user"], db["order"], products, prefs, 1)
    assert [i["new_item_id"] for i in plan["lines"]] == ["custom", "2913673670"]
    assert plan["total_cents"] == 1372 - 9186
    db["order"]["status"] = "pending"
    with pytest.raises(ValueError):
        quote(db["user"], db["order"], products, prefs, 2)
    with pytest.raises(ValueError):
        cents("0.001")


def test_no_match_does_not_silently_drop_one_item(client, session):
    plan = say(client, session, "咖啡机只看 8、7 bar，电脑最低 i7，用礼品卡")["preview"]
    assert not plan["can_confirm"] and len(plan["lines"]) == 1
    assert confirm(client, session, plan["version"]).json()["code"] == "blocked"
    state = say(client, session, "咖啡机不换了")
    assert state["preview"]["can_confirm"] and state["preview"]["total_cents"] == 50
    assert state["writes"] == 0


def test_follow_up_and_insufficient_balance(client, session):
    assert say(client, session, "我想换笔记本")["focus"] == "laptop"
    plan = say(client, session, "最低 i9，礼品卡")["preview"]
    assert not plan["can_confirm"] and "余额" in plan["issues"][0]
    new = say(client, session, "改用信用卡")["preview"]
    assert new["can_confirm"] and new["payment_label"].endswith("4127")
    assert confirm(client, session, plan["version"]).status_code == 409


def test_require_payment(client, session):
    plan = say(client, session, "咖啡机换9bar")["preview"]
    assert not plan["can_confirm"] and plan["payment_method_id"] is None
    assert say(client, session, "用礼品卡")["preview"]["can_confirm"]


@pytest.mark.parametrize("action", ["stockout", "low_balance"])
def test_change_during_confirmation(client, session, action):
    plan = say(client, session, FULL)["preview"]
    client.post(session + "/simulate", json={"action": action}).raise_for_status()
    err = confirm(client, session, plan["version"])
    assert err.status_code == 409 and err.json()["code"] == "changed"
    state = err.json()["state"]
    assert (
        state["order"]["status"] == "delivered" and state["preview"] is None and not state["writes"]
    )
    assert not say(client, session, "重新报价")["preview"]["can_confirm"]
    client.post(session + "/simulate", json={"action": "restore"}).raise_for_status()
    assert confirm(client, session, plan["version"]).status_code == 409
    assert say(client, session, "重新报价")["preview"]["can_confirm"]


def test_concurrent_approval_and_restart(client, session, tmp_path):
    version = say(client, session, FULL)["version"]
    with ThreadPoolExecutor(8) as pool:
        results = list(
            pool.map(
                lambda _: confirm(client, session, version).raise_for_status().json(), range(12)
            )
        )
    assert len({r["receipt"]["request_id"] for r in results}) == 1
    assert sum(r["events"][-1]["writes"] for r in results) == 1
    restart = TestClient(create_app(tmp_path / "db.sqlite"))
    state = restart.get(session).json()
    assert state["order"]["status"] == "exchange requested" and state["writes"] == 1
    assert state["order"]["exchange_price_difference"] == 42.55
    assert state["payments"][0]["balance_cents"] == 8500
    assert confirm(restart, session, version).json()["receipt"] == state["receipt"]
    assert restart.post(session + "/message", json={"text": FULL}).status_code == 409
    with sqlite3.connect(tmp_path / "db.sqlite") as db:
        assert db.execute("select count(*) from exchanges").fetchone() == (1,)


def test_reset_and_isolation(client, session):
    other = setup_session(client)
    version = say(client, session, FULL)["version"]
    confirm(client, session, version).raise_for_status()
    assert client.get(other).json()["order"]["status"] == "delivered"
    reset = client.post(session + "/reset").json()
    assert reset["writes"] == 0 and reset["verified"] and reset["receipt"] is None
    fresh = say(client, session, FULL)
    assert fresh["version"] > version and confirm(client, session, version).status_code == 409
    assert confirm(client, session, fresh["version"]).json()["writes"] == 1


def test_static_assets_and_ids(client):
    class IDs(HTMLParser):
        ids = []

        def handle_starttag(self, tag, attrs):
            if "id" in dict(attrs):
                self.ids.append(dict(attrs)["id"])

    ids = IDs()
    ids.feed(client.get("/").text)
    assert len(ids.ids) == len(set(ids.ids))
    for file in ["mark.svg", "coffee.svg", "laptop.svg", "app.js", "styles.css"]:
        assert client.get("/static/" + file).status_code == 200
    assert client.get("/health").json()["mode"] == "offline"
    assert client.post("/test", json={"text": FULL}).json()["edit"]["pressures"] == [8, 9, 7]
