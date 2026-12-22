"""Build the offline demo strictly from the pinned public retail database."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
REVISION = "9daa383b5fe51615248e320759c86a9e100ba5fa"
SOURCE = f"https://raw.githubusercontent.com/sierra-research/tau2-bench/{REVISION}/data/tau2/domains/retail/db.json"
DIGEST = "413a65160adbdb5fde0ffc0015c49b6d70250b10c18128de169b597af7766765"


def extract(db):
    user = db["users"]["ivan_hernandez_6923"]
    (order,) = [
        db["orders"][oid] for oid in user["orders"] if db["orders"][oid]["status"] == "delivered"
    ]
    products = {
        item["product_id"]: db["products"][item["product_id"]]
        for item in order["items"]
        if item["name"] in {"Espresso Machine", "Laptop"}
    }
    # Omit unrelated orders, street, tracking and payment history.
    return {
        "source": SOURCE,
        "sha256": DIGEST,
        "user": {
            **{k: user[k] for k in ("user_id", "name", "email", "payment_methods")},
            "zip": user["address"]["zip"],
        },
        "order": {k: order[k] for k in ("order_id", "user_id", "status", "items")},
        "products": products,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / ".data/db.json"
    if not path.exists():
        path.parent.mkdir(exist_ok=True)
        with urlopen(SOURCE, timeout=60) as response:
            data = response.read()
    else:
        data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise SystemExit("Unexpected retail db.json SHA-256")
    if not path.exists():
        path.write_bytes(data)
    target = ROOT / "fixtures/demo.json"
    fixture = extract(json.loads(data))
    if args.check:
        if fixture != json.loads(target.read_bytes()):
            raise SystemExit("Fixture drift")
        print("Verified demo.json against", DIGEST)
    else:
        target.write_text(
            json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
