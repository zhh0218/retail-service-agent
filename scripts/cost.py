"""Summarize completed applications and model API usage without reading transcripts."""

import argparse
import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path


def report(events, input_rate=None, output_rate=None):
    success = sum(e["writes"] for e in events)
    requests = [e for e in events if e.get("engine") in ("openai", "veadk")]
    complete = all(
        e.get("prompt_tokens") is not None and e.get("completion_tokens") is not None
        for e in requests
    )
    prompt = sum(e.get("prompt_tokens") or 0 for e in requests)
    completion = sum(e.get("completion_tokens") or 0 for e in requests)
    price = Decimal(0) if not requests else None
    if requests and complete and input_rate is not None and output_rate is not None:
        price = (prompt * input_rate + completion * output_rate) / 1_000_000
    return {
        "successful_applications": success,
        "replayed_confirmations": sum(e["retry"] for e in events),
        "model_turns": len(requests),
        "model_turn_errors": sum(bool(e.get("error")) for e in requests),
        "reported_prompt_tokens": prompt,
        "reported_completion_tokens": completion,
        "usage_complete": complete,
        "model_api_cost": str(price) if price is not None else None,
        "cost_per_application": str(price / success) if price is not None and success else None,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=Path("var/retail.sqlite3"))
    parser.add_argument("--input-per-million", type=Decimal)
    parser.add_argument("--output-per-million", type=Decimal)
    args = parser.parse_args()
    if any(
        rate is not None and (not rate.is_finite() or rate < 0)
        for rate in (args.input_per_million, args.output_per_million)
    ):
        parser.error("Rates must be finite and non-negative")
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        events = [json.loads(r[0]) for r in db.execute("SELECT event FROM trace")]
    print(json.dumps(report(events, args.input_per_million, args.output_per_million), indent=2))


if __name__ == "__main__":
    main()
