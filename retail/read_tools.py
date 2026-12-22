"""Read-only capabilities. The model may select a capability, never invent its parameters."""

from .catalog import DATA
from .pricing import choose, line
from .service import Problem, current_quote, require_open

NAMES = {"coffee": "Espresso Machine", "laptop": "Laptop"}


def offered(state):
    """A failed pressure lookup unlocks only the next *authorized* pressure."""
    prefs, facts = state["preferences"], state["plan"]["facts"]
    choices = {}
    if "order" not in facts:
        choices["order"] = {"order_id": state["order"]["order_id"]}
    else:
        for target, key in [("coffee", "pressures"), ("laptop", "min_cpu")]:
            if not prefs[key] or target in facts:
                continue
            item = facts["order"]["items"].get(target)
            if item is None:
                return {"handoff": {"reason": "无法唯一识别原商品。"}}
            choices[target] = (
                {"item_id": item, "min_cpu": prefs[key]}
                if target == "laptop"
                else {"item_id": item, "pressure": prefs[key][len(facts.get("misses", []))]}
            )
    if "payment" not in facts:
        choices["payment"] = {"source": prefs["payment"]}
    if choices:
        return choices
    lines = [facts[k] for k in NAMES if k in facts and facts[k]["status"] == "found"]
    delta = sum(i["delta_cents"] for i in lines)
    if facts["payment"].get("balance_cents", max(0, delta)) < delta and "alternatives" not in facts:
        choices["alternatives"] = {"exclude": prefs["payment"]}
    choices["quote"] = {
        "selected": [i["new_item_id"] for i in lines],
        "payment_method_id": facts["payment"].get("id"),
        "amount_cents": delta,
    }
    return choices


def lookup_order(state, order_id):
    require_open(state)
    if state["order"]["order_id"] != order_id:
        raise Problem(403, "ownership", "无法读取这张订单。")
    result = {}
    for key, name in NAMES.items():
        matches = [i["item_id"] for i in state["order"]["items"] if i["name"] == name]
        if len(matches) == 1:
            result[key] = matches[0]
    return dict(status="delivered", items=result)


def lookup_stock(state, item_id, pressure=None, min_cpu=None):
    item = next(i for i in state["order"]["items"] if i["item_id"] == item_id)
    new, reason = choose(
        item,
        DATA["products"][item["product_id"]],
        {"pressures": [pressure] if pressure else None, "min_cpu": min_cpu},
        state["unavailable"],
    )
    if not new:
        return dict(status="missing", reason=reason)
    return dict(status="found", **line(item, new, reason))


def lookup_payment(state, source):
    card = next((c for c in state["payments"] if c["source"] == source), None)
    return dict(status="found", **card) if card else dict(status="missing")


def alternatives(state, exclude):
    return dict(
        status="ask", available=[c["source"] for c in state["payments"] if c["source"] != exclude]
    )


def validate_quote(state, selected, payment_method_id, amount_cents):
    preview = current_quote(state)
    if (
        selected != [i["new_item_id"] for i in preview["lines"]]
        or preview["payment_method_id"] != payment_method_id
        or preview["total_cents"] != amount_cents
    ):
        return dict(status="changed")
    return dict(status="ready" if preview["can_confirm"] else "clarify", preview=preview)


TOOLS = {
    "order": lookup_order,
    "coffee": lookup_stock,
    "laptop": lookup_stock,
    "payment": lookup_payment,
    "alternatives": alternatives,
    "quote": validate_quote,
    "handoff": lambda state, reason: dict(status="handoff", reason=reason),
}


def execute(state, action, arguments):
    require_open(state)
    if not state["plan"] or offered(state).get(action) != arguments or action not in TOOLS:
        raise Problem(409, "choice", "工具或参数已过期。")
    result = TOOLS[action](state, **arguments)
    facts = state["plan"]["facts"]
    if action == "coffee" and result["status"] == "missing":
        misses = facts.setdefault("misses", [])
        misses.append(arguments["pressure"])
        if len(misses) < len(state["preferences"]["pressures"]):
            return result
    if action != "quote":
        facts[action] = result
    return result


def context(state, choices):
    """No identity, account, order ID, SKU or free-form shopper strings in the planner prompt."""
    facts = state["plan"]["facts"]
    summary = {
        key: {
            k: v
            for k, v in result.items()
            if k in ("status", "balance_cents", "delta_cents", "available", "new_options")
        }
        for key, result in facts.items()
        if isinstance(result, dict)
    }
    return {
        "preferences": state["preferences"],
        "observations": summary,
        "missing_pressures": facts.get("misses", []),
        "allowed": {
            key: {
                k: v
                for k, v in val.items()
                if k in ("min_cpu", "pressure", "source", "amount_cents")
            }
            for key, val in choices.items()
        },
    }
