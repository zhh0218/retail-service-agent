"""Offline data check for the retail experiment. Never import this into the Agent."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / ".data"
INDEX = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
ROOT = f"https://raw.githubusercontent.com/sierra-research/tau2-bench/{INDEX['revision']}/data/tau2"


HASHES = {
    "db.json": "413a65160adbdb5fde0ffc0015c49b6d70250b10c18128de169b597af7766765",
    "retail_50.json": "dc7490f023d1bf9c345edf9c37a8e658298ac3a5be884e012bfb271b3678f2be",
    "tasks.json": "8e03ebce7901bd6218e7a7dc3105faa9324091a68058f7fe61c65262868812e8",
}


def load(relative):
    path = CACHE / Path(relative).name
    if path.exists():
        raw = path.read_bytes()
    else:
        with urlopen(f"{ROOT}/{relative}", timeout=60) as source:
            raw = source.read()
    check(hashlib.sha256(raw).hexdigest() == HASHES[path.name], f"SHA-256 mismatch for {path.name}")
    if not path.exists():
        CACHE.mkdir(exist_ok=True)
        path.write_bytes(raw)
    return json.loads(raw, parse_float=Decimal)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    tasks = {row["id"]: row for row in load("domains/retail/tasks.json")}
    subset = set(load("task_subsets/retail_50.json")["task_ids"])
    dev, held = map(set, (INDEX["dev_task_ids"], INDEX["regression_task_ids"]))
    check(len(dev) == len(held) == 8 and dev.isdisjoint(held), "Invalid or overlapping task IDs")
    check(dev | held <= (tasks.keys() & subset) and "58" in dev, "Task missing from retail_50")
    print("OK  8 development tasks + 8 regression tasks, all in retail_50")

    # Only the offline verifier can see the reference action. Recompute prices from raw data.
    db = load("domains/retail/db.json")
    actions = tasks["58"]["evaluation_criteria"]["actions"]
    (ref,) = [a["arguments"] for a in actions if a["name"] == "exchange_delivered_order_items"]
    order = db["orders"][ref["order_id"]]
    check(order["status"] == "delivered", "Order not eligible for exchange")
    old = {i["name"]: i for i in order["items"]}
    coffee, laptop = old["Espresso Machine"], old["Laptop"]

    def available(item):
        variants = db["products"][item["product_id"]]["variants"].values()
        return [v for v in variants if v["available"] and v["item_id"] != item["item_id"]]

    pressures = ["8 bar", "9 bar", "7 bar"]
    new_coffee = min(
        (
            v
            for v in available(coffee)
            if v["options"]["pressure"] in pressures
            and all(v["options"][k] == coffee["options"][k] for k in ("capacity", "type"))
        ),
        key=lambda v: pressures.index(v["options"]["pressure"]),
    )
    new_laptop = min(
        (v for v in available(laptop) if v["options"]["processor"] in {"i7", "i9"}),
        key=lambda v: v["price"],
    )
    selected = {coffee["item_id"]: new_coffee["item_id"], laptop["item_id"]: new_laptop["item_id"]}
    check(selected == dict(zip(ref["item_ids"], ref["new_item_ids"], strict=True)), "SKU mismatch")
    delta_a = new_coffee["price"] - coffee["price"]
    delta_b = new_laptop["price"] - laptop["price"]
    check((delta_a, delta_b) == (Decimal("42.05"), Decimal("0.50")), "Unexpected price deltas")
    card = db["users"][order["user_id"]]["payment_methods"][ref["payment_method_id"]]
    check(
        card["source"] == "gift_card" and card["balance"] >= delta_a + delta_b,
        "Insufficient gift card",
    )
    print(
        f"OK  task 58 | {new_coffee['options']['pressure']} | {new_laptop['options']['processor']} | "
        f"USD {delta_a:.2f} + {delta_b:.2f} = {delta_a + delta_b:.2f} | gift card covers price"
    )
    print("Data only. No model call, transaction or benchmark score.")


if __name__ == "__main__":
    main()
