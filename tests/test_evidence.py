import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from retail.api import create_app
from retail.dialogue import Edit

CASES = json.loads((Path(__file__).parents[1] / "eval/transactions.json").read_bytes())
SEED = dict(order_id="#W5838674", pressures=[9], min_cpu=7, payment="gift_card")


def session(client):
    url = "/api/sessions/" + client.post("/api/sessions").json()["session_id"]
    client.post(
        url + "/verify", json={"first_name": "Ivan", "last_name": "Hernandez", "zip": "92133"}
    ).raise_for_status()
    return url


@pytest.mark.parametrize("case", CASES, ids=[r["id"] for r in CASES])
def test_rules_original_and_variants(tmp_path, case):
    client = TestClient(create_app(tmp_path / "test.db"))
    url = session(client)
    if case["start"] == "两件":
        client.post(url + "/preview", json=SEED).raise_for_status()
    result = client.post(url + "/message", json={"text": case["text"]}).raise_for_status().json()
    expected = case["expected"]
    preview = result["preview"] or {}
    assert result["writes"] == 0
    if isinstance(expected, dict):
        assert result["preferences"] == expected["preferences"]
        assert preview["can_confirm"] == expected["can_confirm"]
        assert preview["total_cents"] == expected["cents"]
    else:
        assert not preview.get("can_confirm")
        if expected == "clear":
            assert not any(result["preferences"].values())
        if expected == "handoff":
            assert result["handoff"]
        if expected == "pause":
            assert result["blocks"] or preview.get("issues")


@pytest.mark.parametrize("engine", ["veadk", "openai"])
@pytest.mark.parametrize(
    "text,proposal,field",
    [
        ("笔记本至少i9，信用卡", Edit(min_cpu=7, payment="credit_card"), "min_cpu"),
        ("咖啡机想继续用旧的", Edit(remove_laptop=True), "min_cpu"),
        ("还是用礼品卡", Edit(payment="credit_card"), "payment"),
        ("咖啡机只接受8bar", Edit(pressures=[9]), "pressures"),
        ("礼卡和信用卡各付一半", Edit(payment="gift_card"), "split"),
        ("水箱要两千毫升，刷信用卡", Edit(payment="credit_card"), "capacity"),
        ("走信用卡，机器一定要金属制", Edit(payment="credit_card"), "spec"),
        ("内存必须是128GB", Edit(min_cpu=5), "ram"),
    ],
)
def test_conflict_stays_blocked(tmp_path, text, proposal, field, engine):
    def fake(*args):
        return proposal, {"model_calls": 1}

    fake.mode = engine
    db = tmp_path / "test.db"
    client = TestClient(create_app(db, fake))
    url = session(client)
    base = client.post(url + "/preview", json=SEED).json()
    state = client.post(url + "/message", json={"text": text}).json()
    assert (
        not state["preview"] and not state["writes"] and state["preferences"] == base["preferences"]
    )
    assert field in {v["field"] for v in state["blocks"]}
    assert all(f["fragment"] in text for f in state["review"]["fields"])
    client = TestClient(create_app(db))
    later = client.post(url + "/message", json={"text": "重新报价"}).json()
    assert later["blocks"] == state["blocks"] and not later["preview"]
    assert client.post(url + "/preview", json=SEED).status_code == 409
    assert (
        client.post(
            url + "/confirm", json={"version": base["version"], "confirmed": True}
        ).status_code
        == 409
    )
    payload = dict(
        confirmed=True, version=later["version"], block_ids=[b["id"] for b in later["blocks"]]
    )
    assert (
        client.post(url + "/resolve", json={**payload, "version": base["version"]}).status_code
        == 409
    )
    resolved = client.post(url + "/resolve", json=payload).raise_for_status().json()
    assert not resolved["preview"] and not resolved["blocks"] and not resolved["writes"]
    assert client.post(url + "/message", json={"text": "重新报价"}).json()["preview"]["can_confirm"]


@pytest.mark.parametrize(
    "spec",
    [
        "1800 mL",
        "2.25 公升",
        "二点五升",
        "两升半",
        "1.8L",
        "２０００ｍＬ",
        "2000毫升",
        "一点八公升",
        "2千毫升",
        "仅限不锈钢",
        "材质要耐高温",
        "一定要带保温功能",
    ],
)
def test_additional_spec_and_card(tmp_path, spec):
    client = TestClient(create_app(tmp_path / "capacity.db"))
    url = session(client)
    base = client.post(url + "/preview", json=SEED).json()
    state = client.post(url + "/message", json={"text": "用信用卡付，咖啡机" + spec}).json()
    assert state["blocks"] and state["preferences"] == base["preferences"]
    assert not state["preview"] and not state["writes"]
    assert not client.post(url + "/message", json={"text": "重新报价"}).json()["preview"]


@pytest.mark.parametrize(
    "text",
    [
        "电脑要锐龙，刷信用卡",
        "改信用卡，咖啡机得带磨豆器",
        "礼品卡余额不够再换信用卡",
        "用信用卡，先别提交",
        "不要礼品卡",
        "电脑换i7但先暂停",
        "信用卡付，咖啡机改成9.5bar",
    ],
)
def test_guard_new_terms(tmp_path, text):
    c = TestClient(create_app(tmp_path / "d"))
    url = session(c)
    base = c.post(url + "/preview", json=SEED).json()
    state = c.post(url + "/message", json=dict(text=text)).json()
    assert state["blocks"] and not state["preview"]
    assert state["preferences"] == base["preferences"]


def test_scope_ambiguity(tmp_path):
    c = TestClient(create_app(tmp_path / "d"))
    url = session(c)
    c.post(url + "/preview", json=SEED).raise_for_status()
    for text in ["两件都要换，到确认时我就换咖啡机", "确认", "重新报价"]:
        state = c.post(url + "/message", json=dict(text=text)).json()
        assert (
            state["blocks"][0]["field"] == "scope" and not state["preview"] and not state["writes"]
        )


def test_preflight_survives_concurrent_edits(tmp_path):
    def slow(*args):
        response = c.post(url + "/preview", json=SEED)
        assert response.status_code == 409 and response.json()["code"] == "blocked"
        return Edit(payment="credit_card"), {"model_calls": 1}

    c = TestClient(create_app(tmp_path / "d", slow))
    url = session(c)
    c.post(url + "/preview", json=SEED).raise_for_status()
    state = c.post(url + "/message", json={"text": "电脑必须64GB，刷信用卡"}).json()
    assert state["blocks"][0]["field"] == "ram" and not state["preview"]
