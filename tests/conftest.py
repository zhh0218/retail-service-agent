"""Tests never inherit a real model endpoint."""

import os

for key in [k for k in os.environ if k.startswith("RETAIL_")]:
    os.environ.pop(key, None)
os.environ["RETAIL_DB"] = "var/pytest-bootstrap.sqlite3"
