"""Interleaved edits, stale confirmations, model conflicts and accounting."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from retail.api import create_app
from retail.dialogue import Edit, parse
from retail.provider import parse_edit
from scripts.cost import report


def test_late_inference_must_not_overwrite_new_selection(tmp_path):
    def slow_model(text, prefs, focus, rid):
        # Simulate a newer form submission completing during an in-flight inference.
        new = client.post(
            url + "/preview", json={"order_id": "#W5838674", "min_cpu": 7, "payment": "credit_card"}
        )
        new.raise_for_status()
        return Edit(pressures=[9]), {"model_calls": 1}

    client = TestClient(create_app(tmp_path / "demo.sqlite", slow_model))
    url = "/api/sessions/" + client.post("/api/sessions").json()["session_id"]
    client.post(
        url + "/verify", json={"email": "ivan.hernandez1120@example.com"}
    ).raise_for_status()
    result = client.post(url + "/message", json={"text": "只换咖啡机"})
    assert result.status_code == 409 and result.json()["code"] == "concurrent"
    state = client.get(url).json()
    assert state["preview"]["total_cents"] == 50 and not state["writes"]


@pytest.mark.parametrize(
    "body",
    [
        {"action": "explain", "remove_coffee": True, "focus": "laptop"},
        {"min_cpu": 7, "remove_laptop": True},
        {"action": "submit"},
        {"action": "edit", "item_id": "abc"},
        {"pressures": [9.0]},
        {"min_cpu": 8},
        {},
    ],
)
def test_untrusted_output(body):
    with pytest.raises(ValueError):
        parse_edit(body)


def test_usage_denominator_and_missing_tokens():
    events = [
        dict(writes=0, retry=False, engine="veadk", prompt_tokens=900, completion_tokens=60),
        dict(writes=1, retry=False),
        dict(writes=0, retry=True),
    ]
    assert report(events)["model_api_cost"] is None
    stats = report(events, Decimal(2), Decimal(5))
    assert stats["replayed_confirmations"] == 1
    assert Decimal(stats["cost_per_application"]) == Decimal("0.0021")
    assert report([])["cost_per_application"] is None
    events.append(dict(writes=0, retry=False, engine="openai", error="provider_error"))
    assert report(events, Decimal(2), Decimal(5))["cost_per_application"] is None


def test_conditional_and_constraints():
    edit = parse("咖啡机按 8、9、7 bar，若都没有就不换咖啡机，先用礼品卡", {})
    assert edit.pressures == [8, 9, 7] and not edit.remove_coffee
    assert parse("咖啡机换成2升胶囊款9bar", {}).action == "clarify"
    assert parse("咖啡机保留1.5升，9bar", {}).pressures == [9]
    assert parse("两件全取消", {}).action == "clear"
    assert parse("总差价是多少？", {}).action == "repeat"
