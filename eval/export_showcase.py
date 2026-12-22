"""Export only the two example products and their matching variants. No eval labels."""

import json
from decimal import Decimal
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def extract():
    db = json.loads((BASE / ".data" / "db.json").read_bytes(), parse_float=Decimal)
    order = db["orders"]["#W5838674"]
    methods = db["users"][order["user_id"]]["payment_methods"].values()
    (card,) = [m for m in methods if m["source"] == "gift_card"]
    public = {"order": order["order_id"], "balance": int(card["balance"] * 100)}
    for item in order["items"]:
        if item["name"] not in {"Espresso Machine", "Laptop"}:
            continue
        coffee = item["name"] == "Espresso Machine"
        variants = db["products"][item["product_id"]]["variants"].values()
        options = []
        for v in variants:
            if not v["available"] or v["item_id"] == item["item_id"]:
                continue
            spec = v["options"]
            if coffee and any(spec[k] != item["options"][k] for k in ("type", "capacity")):
                continue
            key = int(spec["pressure"].split()[0] if coffee else spec["processor"][1:])
            options.append({"key": key, "price": int(v["price"] * 100), "id": v["item_id"]})
        public["coffee" if coffee else "laptop"] = {
            "id": item["item_id"],
            "price": int(item["price"] * 100),
            "options": options,
        }
    return public


if __name__ == "__main__":
    output = json.dumps(extract(), ensure_ascii=False, indent=2)
    (BASE / "showcase" / "catalog.js").write_text(f"const sample = {output};\n", encoding="utf-8")
