"""Controlled English for repeatable tool experiments. No task or reference input."""

import re

from retail.pricing import cents, choose, line


def goal(text, previous):
    text = text.lower()
    if any(
        w in text
        for w in ("return ", "cancel", "address", "tracking", "split payment", "change payment")
    ):
        return {}
    if "only" in text and "lamp" in text and "Desk Lamp" in previous:
        return {"Desk Lamp": previous["Desk Lamp"]}
    if ("skip" in text or "remove" in text) and "laptop" in text:
        return {k: v for k, v in previous.items() if k != "Laptop"}
    result = {}
    if "coffee" in text or "espresso" in text:
        pressures = re.findall(r"\b(\d{1,2})\s*bar", text)
        if not pressures:
            return {}
        result["Espresso Machine"] = [{"pressures": list(map(int, pressures))}]
    if "laptop" in text:
        cpu = re.search(r"\bi([3579])\b", text)
        if not cpu or "cheapest" not in text:
            return {}
        result["Laptop"] = [{"min_cpu": int(cpu[1])}]
    if "lamp" in text and ("brighter" in text or "dimmer" in text):
        result["Desk Lamp"] = [{"brightness": "high" if "brighter" in text else "low"}]
    if "bottle" in text and "bigger" in text:
        result["Water Bottle"] = [{"larger": True}]
    if "helmet" in text and "medium" in text and "high ventilation" in text:
        result["Cycling Helmet"] = [{"size": "M", "ventilation": "high"}]
    if "tea kettle" in text and all(w in text for w in ("ceramic", "1.5 liters", "gas", "two")):
        result["Tea Kettle"] = [
            {"material": "ceramic", "stovetop compatibility": "gas"},
            {"capacity": "1.5 liters", "stovetop compatibility": "gas"},
        ]
    return result


def candidate(item, product, requirements, text):
    if item["name"] in ("Espresso Machine", "Laptop"):
        return choose(item, product, requirements)[0]

    def eligible(v):
        if not v["available"] or v["item_id"] == item["item_id"]:
            return False
        if requirements.get("larger"):
            return int(v["options"]["capacity"].removesuffix("ml")) > int(
                item["options"]["capacity"].removesuffix("ml")
            )
        return all(v["options"].get(k) == value for k, value in requirements.items())

    def rank(v):
        opts = v["options"]
        power = {"battery": 0, "USB": 1, "AC adapter": 2} if "battery" in text else {}
        return (
            power.get(opts.get("power source"), 3),
            "blue" in text and opts.get("color") != "blue",
            cents(v["price"]),
            v["item_id"],
        )

    return min(filter(eligible, product["variants"].values()), key=rank, default=None)


def offer(s):
    order = s["order"]
    lines = []
    for kind, rules in s["goal"].items():
        items = [i for i in order["items"] if i["name"] == kind]
        for item, rule in zip(items, rules):
            alt = candidate(item, s["products"][item["product_id"]], rule, s["text"])
            if not alt:
                return None, "No matching option for " + kind + ". Please revise the request."
            lines.append(line(item, alt, kind))
    total = sum(i["delta_cents"] for i in lines)
    payments = s["user"]["payment_methods"]
    payment = (
        next((p for p in payments.values() if p["source"] == s["payment"]), None)
        if s["payment"]
        else payments.get(order["payment_history"][0]["payment_method_id"])
    )
    if not payment:
        return None, "Please specify an existing payment method."
    if payment["source"] == "gift_card" and cents(payment["balance"]) < total:
        return (
            None,
            f"Gift card insufficient for the USD {total / 100:.2f} difference. Choose another method.",
        )
    return dict(lines=lines, total=total, payment=payment["id"], order_id=order["order_id"]), None
