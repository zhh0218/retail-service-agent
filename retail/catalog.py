"""Local demo data is never imported by the benchmark adapter."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "fixtures/demo.json").read_bytes())
