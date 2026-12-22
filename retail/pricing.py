"""Functional quote engine. Prices in the public API are integer USD cents."""

import re
from decimal import Decimal

LABELS = {
    "Espresso Machine": "咖啡机",
    "Laptop": "笔记本电脑",
    "Vacuum Cleaner": "吸尘器",
    "Wall Clock": "挂钟",
    "Desk Lamp": "台灯",
}


def cents(price):
    value = Decimal(str(price)) * 100
    if value != value.to_integral_value():
        raise ValueError("商品价格精度超过美分")
    return int(value)


def money(value):
    return f"{value / 100:,.2f} 美元"


def choose(item, product, prefs, unavailable=()):
    """Select only another available variant of the very same product."""
    variants = [
        v
        for v in product["variants"].values()
        if v["available"] and v["item_id"] != item["item_id"] and v["item_id"] not in unavailable
    ]
    if item["name"] == "Espresso Machine":
        ranked = [f"{p} bar" for p in prefs["pressures"]]
        matches = [
            v
            for v in variants
            if v["options"]["pressure"] in ranked
            and all(v["options"][k] == item["options"][k] for k in ("capacity", "type"))
        ]
        if not matches:
            return (
                None,
                f"保留容量和类型后，{'、'.join(ranked)} 均无可售咖啡机。请更换压力条件或移除此件。",
            )
        new = min(
            matches,
            key=lambda v: (ranked.index(v["options"]["pressure"]), cents(v["price"]), v["item_id"]),
        )
        pressure = new["options"]["pressure"]
        skipped = ranked[: ranked.index(pressure)]
        reason = "容量和类型不变，"
        if skipped:
            reason += "、".join(skipped) + " 无匹配，"
        return new, reason + f"按偏好选 {pressure}。"
    if item["name"] != "Laptop":
        raise ValueError("不支持该商品")
    level = prefs["min_cpu"]
    matches = [
        v
        for v in variants
        if re.fullmatch(r"i\d+", v["options"]["processor"])
        and int(v["options"]["processor"][1:]) >= level
    ]
    if not matches:
        return None, f"暂无可售的 i{level} 或更高配置。请调整要求或移除此件。"
    new = min(matches, key=lambda v: (cents(v["price"]), v["item_id"]))
    return new, f"在 {len(matches)} 款可售的 i{level} 及以上配置中价格最低。"


def line(item, new, reason):
    old_price, new_price = cents(item["price"]), cents(new["price"])
    return {
        "name": LABELS.get(item["name"], item["name"]),
        "product_id": item["product_id"],
        "old_item_id": item["item_id"],
        "new_item_id": new["item_id"],
        "old_options": item["options"],
        "new_options": new["options"],
        "old_cents": old_price,
        "new_cents": new_price,
        "delta_cents": new_price - old_price,
        "reason": reason,
    }


def cards(user, low_balance):
    result = []
    for card in user["payment_methods"].values():
        if card["source"] == "gift_card":
            result.append(
                dict(
                    source="gift_card",
                    id=card["id"],
                    label="礼品卡",
                    balance_cents=0 if low_balance else cents(card["balance"]),
                )
            )
        elif card["source"] == "credit_card":
            result.append(
                dict(source="credit_card", id=card["id"], label=f"信用卡 · {card['last_four']}")
            )
    return result


def quote(user, order, products, prefs, version, unavailable=(), low_balance=False):
    if order["user_id"] != user["user_id"] or order["status"] != "delivered":
        raise ValueError("订单不属于该顾客或状态不支持换货")
    lines, issues = [], []
    for name, key in (("Espresso Machine", "pressures"), ("Laptop", "min_cpu")):
        if not prefs.get(key):
            continue
        items = [i for i in order["items"] if i["name"] == name]
        if len(items) != 1:
            issues.append(f"无法唯一定位{LABELS[name]}，请转人工核对。")
            continue
        item = items[0]
        new, reason = choose(item, products[item["product_id"]], prefs, unavailable)
        if new is None:
            issues.append(reason)
        else:
            lines.append(line(item, new, reason))
    total = sum(i["delta_cents"] for i in lines)
    card = next((c for c in cards(user, low_balance) if c["source"] == prefs.get("payment")), None)
    if not card:
        issues.append("请选择礼品卡或信用卡，再核对报价。")
    elif card["source"] == "gift_card" and card["balance_cents"] < total:
        issues.append(f"礼品卡余额 {money(card['balance_cents'])}，不足以补差价。是否改用信用卡？")
    if not lines and not prefs.get("pressures") and not prefs.get("min_cpu"):
        issues.append("请告诉我要更换的商品和规格。")
    return {
        "version": version,
        "order_id": order["order_id"],
        "lines": lines,
        "total_cents": total,
        "payment_method_id": card["id"] if card else None,
        "payment_label": card["label"] if card else "待选择",
        "issues": issues,
        "can_confirm": bool(lines) and not issues,
    }


def describe(preview):
    details = [f"{i['name']}：{i['reason']}" for i in preview["lines"]]
    if preview["lines"]:
        total = preview["total_cents"]
        charge = "需补" if total >= 0 else "应退"
        prefix = "已匹配商品小计" if preview["issues"] else f"{len(preview['lines'])} 件合计"
        details.append(f"{prefix}{charge} {money(abs(total))} · {preview['payment_label']}。")
    if preview["can_confirm"]:
        details.append("每单只能换货一次。请列全所有商品后再确认。")
    return "\n".join(details + preview["issues"])
