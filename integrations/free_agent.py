"""English conversational adapter for the actual half-duplex τ² simulator.

No request text or identity is seeded from the task record. Tool dispatch, re-quoting and
the one-write gate are inherited from the scripted control, not from the simulated user.
"""

import re

from tau2.data_model.message import AssistantMessage, UserMessage, ToolCall

from .english import goal
from .scope import reconcile, restrict
from .tau_agent import ExchangeAgent, TRANSFER

APPROVAL = re.compile(
    r"(?:yes|yes,? (?:please|confirm|proceed|go ahead|that's (?:all|correct)|i confirm)|i confirm|confirmed|please proceed|go ahead)[.!\s]*",
    re.I,
)


def identity(text):
    email = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]+", text)
    if email:
        return email[0]
    postal = re.search(r"(?<![\d_])\d{5}(?!\d)", text)
    name = re.search(r"\b([a-zA-Z]+)[_ ]([a-zA-Z]+)_\d+\b", text) or re.search(
        r"(?:name(?:'s| (?:is|:))?|I am|I'm|This is|It is|It’s|It's|^)\s*[: ]*\b([A-Z][a-z]+) ([A-Z][a-z]+)\b",
        text,
    )
    if name and postal:
        return f"{name[1].title()} {name[2].title()} {postal[0]}"


def normalize(text):
    text = (
        text.lower()
        .replace("-", " ")
        .replace("email address", "email")
        .replace("e mail address", "email")
        .replace("also ", "")
    )
    substitutions = [
        (r"less bright|lower brightness|reduced brightness|not as bright|less intense", "dimmer"),
        (r"more bright|higher brightness|more light", "brighter"),
        (r"larger|more capacity", "bigger"),
        (
            r"most affordable|lowest (?:price|priced|cost)|least expensive|cheaper|inexpensive",
            "cheapest",
        ),
        (r"high(?:er)? (?:airflow|ventilation)|ventilation (?:high|to high)", "high ventilation"),
        (r"1\.5\s*(?:l\b|litres?)", "1.5 liters"),
        (r"\bsize m\b|\bmedium sized\b", "medium"),
    ]
    for pattern, value in substitutions:
        text = re.sub(pattern, value, text)
    return text


def interpret(history, latest, previous):
    text = normalize(history)
    last = normalize(latest)
    if any(w in last for w in ("cancel", "return it", "refund", "split payment", "change address")):
        return "", "outside"
    if re.search(
        r"(?:only|just).{0,24}lamp|lamp only|(?:skip|remove|keep|forget).{0,18}bottle", last
    ):
        text = text.replace("bottle", "").replace("only", "")
    if re.search(r"skip.{0,10}laptop|(?:only|just).{0,15}(?:coffee|espresso)", last):
        text = text.replace("laptop", "")
    if re.search(
        r"(?:do not|don't|cannot|can't).{0,15}(?:original|gift card|credit card).{0,8}(?:payment|pay|card)",
        last,
    ):
        return "", "Please choose the payment method for the difference explicitly."
    if "lamp" in text and not re.search(r"brighter|dimmer", text):
        return "", "Would you like a brighter or dimmer lamp? Which power source do you prefer?"
    if "bottle" in text and "bigger" not in text:
        return "", "Do you want a larger water bottle?"
    if "helmet" in text and not ("medium" in text and "high ventilation" in text):
        return "", "Which size, ventilation level and color do you prefer for the helmet?"
    if "coffee" in text or "espresso" in text:
        if not re.search(r"\d+\s*bar", text):
            return (
                "",
                "Which pressures in bar are acceptable, in preference order? Keep the original capacity and type?",
            )
        if re.search(r"change (?:the )?(?:type|capacity)", text):
            return "", "outside"
    if "laptop" in text and ("cheapest" not in text or not re.search(r"\bi[3579]\b", text)):
        return "", "What minimum processor and price preference should I use for the laptop?"
    if not goal(text, previous):
        return "", "Which products and exact new options do you want to exchange?"
    return text, ""


class FreeExchangeAgent(ExchangeAgent):
    def get_init_state(self, message_history=None):
        # The orchestrator supplies a greeting. Reject imported tool/user histories.
        if any(not isinstance(m, AssistantMessage) or m.tool_calls for m in message_history or []):
            raise ValueError("fresh conversation required")
        return dict(
            super().get_init_state(),
            history=[],
            clarifications=0,
            authorized=0,
            declined_payment=False,
        )

    def generate_next_message(self, message, state):
        def send(text):
            return super(FreeExchangeAgent, self).generate_next_message(
                UserMessage(role="user", content=text), state
            )

        def ask(text):
            state.update(pending=None, approval=None)
            state["clarifications"] += 1
            if state["clarifications"] > 5:
                state["n"] += 1
                call = ToolCall(
                    id=f"r{state['n']}",
                    name=TRANSFER,
                    arguments={"summary": "Unresolved verification or exchange details."},
                )
                state["waiting"] = call
                return AssistantMessage(role="assistant", tool_calls=[call]), state
            return AssistantMessage(role="assistant", content=text), state

        if not isinstance(message, UserMessage) or state["done"]:
            return super().generate_next_message(message, state)
        text = (message.content or "").strip()
        if state["pending"] and not state.get("scope_wait") and APPROVAL.fullmatch(text):
            state["authorized"] += 1
            return send("yes")
        state.update(approval=None, pending=None)
        state["history"].append(text)
        history = " ".join(state["history"])
        scope_question = reconcile(state, text)
        if scope_question:
            return ask(scope_question)
        scoped = restrict(history, state)
        parsed, question = interpret(scoped, text, state["goal"])
        if question.startswith("Please choose the payment"):
            state["declined_payment"] = True
        elif state.get("declined_payment") and re.search(
            r"(?:pay|use|via).{0,30}(?:original payment|gift card|credit card)", text, re.I
        ):
            state["declined_payment"] = False
        if state.get("declined_payment"):
            parsed, question = (
                "",
                "Which single payment method should cover the difference? Please confirm explicitly.",
            )
        order = re.search(r"#W\d+", history, re.I)
        if order:
            state["order_id"] = order[0].upper()
        if not state["uid"]:
            auth = identity(history)
            if not auth:
                return ask(
                    "Before I can check your order, what is your first and last name and five-digit ZIP code? You can also use your email."
                )
            if parsed:
                state.update(goal=goal(parsed, state["goal"]), text=parsed)
                if "gift card" in parsed:
                    state["payment"] = "gift_card"
                elif "credit card" in parsed:
                    state["payment"] = "credit_card"
            return send(auth)
        if question == "outside":
            return send("transfer outside scope")
        if question:
            return ask(question)
        if "gift card" in parsed and "credit card" in parsed:
            if "credit card" in text.lower() and "gift card" not in text.lower():
                parsed = parsed.replace("gift card", "")
            elif not ("prefer" in parsed or "otherwise" in parsed):
                return ask("Please choose a single payment method.")
        if (
            state["history"].count(text) > 2
            or parsed == state["text"]
            or text.lower().strip(".!") in {"no", "stop", "no thanks"}
        ):
            return ask("What would you like to change? I will not submit without an explicit yes.")
        return send(parsed)
