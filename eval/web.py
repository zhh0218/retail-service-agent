"""Headless UI regression. Install the isolated browser dependency described in docs/acceptance.md."""

import argparse
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from eval.acceptance_http import ROOT, start


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--port", type=int, default=0, help="API port (default: auto-select)")
    args = parser.parse_args()
    config = {}
    if args.local:
        config.update(
            RETAIL_OPENAI_BASE_URL="http://127.0.0.1:18183/v1", RETAIL_OPENAI_MODEL="local-qwen"
        )
    artifacts = ROOT / "var/web"
    artifacts.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["NODE_PATH"] = str(ROOT / ".data/ui/node_modules")
    if os.name == "nt":
        env.setdefault(
            "BROWSER_EXE",
            str(Path(os.environ["PROGRAMFILES(X86)"]) / "Microsoft/Edge/Application/msedge.exe"),
        )
    with TemporaryDirectory(dir=artifacts) as tmp, start(tmp, args.port, config=config) as base:
        subprocess.run(
            ["node", "eval/web.cjs", base, "local" if args.local else "offline"],
            env=env,
            check=True,
            timeout=145,
            cwd=ROOT,
        )


if __name__ == "__main__":
    main()
