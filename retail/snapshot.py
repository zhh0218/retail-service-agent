"""Copy and validate an SQLite order snapshot, never overwrite an existing file."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path


def copy(source, target):
    if not source.is_file():
        raise FileNotFoundError(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        target.touch(exist_ok=False)
        try:
            with closing(sqlite3.connect(target)) as out:
                db.backup(out)
                if out.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise RuntimeError("integrity check failed")
                count = out.execute("SELECT count(*) FROM exchanges").fetchone()[0]
                if out.execute("PRAGMA foreign_key_check").fetchall():
                    raise RuntimeError("invalid receipt link")
                return count
        except Exception:
            target.unlink(missing_ok=True)
            raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    parser.add_argument(
        "--source", type=Path, default=Path(os.environ.get("RETAIL_DB", "var/retail.sqlite3"))
    )
    args = parser.parse_args()
    print("Verified snapshot", args.target, "receipts:", copy(args.source, args.target))


if __name__ == "__main__":
    main()
