import pytest

from integrations.scope import mentioned, reconcile, restrict


@pytest.mark.parametrize(
    "request_text,choice,kept",
    [
        (
            "Replace the laptop and espresso machine. When you ask for confirmation, exchange the laptop.",
            "Just the notebook.",
            "Laptop",
        ),
        (
            "I need a larger water bottle and brighter lamp. If you ask me to confirm I'll replace my lamp.",
            "The desk lamp only.",
            "Desk Lamp",
        ),
        (
            "Exchange my helmet and kettle. Upon approval I want the helmet.",
            "I'd like to exchange the helmet.",
            "Cycling Helmet",
        ),
        (
            "Exchange the computer and desk lamp. Replace the lamp when I approve.",
            "lamp",
            "Desk Lamp",
        ),
    ],
)
def test_conditional_subset_requires_new_scope_and_fresh_quote(request_text, choice, kept):
    state = dict(goal={}, pending={"draft": 1}, approval={"old": 1})
    assert reconcile(state, request_text)
    assert not state["pending"] and not state["approval"]
    for ambiguous in ["Yes.", "Yes, please confirm.", "Maybe just one?", "No."]:
        assert reconcile(state, ambiguous)
        assert state["scope_wait"] and not state["pending"]
    assert not reconcile(state, choice)
    assert state["chosen"] == [kept] and not state["pending"] and not state["approval"]
    assert mentioned(restrict(request_text, state)) == {kept}


def test_cross_turn_and_all():
    state = dict(goal={"Laptop": [], "Tea Kettle": []}, pending={"old": 1})
    assert reconcile(state, "If asked to confirm, I want the tea kettle.")
    assert reconcile(state, "I want to exchange the laptop and the kettle.")
    assert reconcile(state, "Yes.")
    assert not reconcile(state, "Both items.")
    assert set(state["chosen"]) == set(state["goal"]) and not state["pending"]


def test_inventory_fallback_is_not_scope_approval():
    state = dict(goal={})
    assert not reconcile(
        state, "Coffee machine and laptop. If 8 bar is unavailable, try 9 instead."
    )
    assert not state.get("scope_wait")
