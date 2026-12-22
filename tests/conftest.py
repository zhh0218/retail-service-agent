"""Tests never inherit a real model endpoint."""

import os

for key in ("RETAIL_OPENAI_BASE_URL", "RETAIL_OPENAI_API_KEY", "RETAIL_VEADK_URL"):
    os.environ.pop(key, None)
os.environ["RETAIL_DB"] = "var/pytest-bootstrap.sqlite3"
