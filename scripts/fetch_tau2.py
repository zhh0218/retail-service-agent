"""Fetch only the source and retail files required for the pinned tau2 experiment."""

import hashlib
import json
import tarfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DST = ROOT / ".data/tau2"
REV = json.loads((ROOT / "eval/tasks.json").read_bytes())["revision"]
PACK = "data/tau2/multilingual/en/pack.yaml"
CHECKS = {
    PACK: "6453ef2c2f06ca34fb0a4f90841780913a2f7af28b680a08be402190876e6435",
    "pyproject.toml": "80c3918930e23f14de11c948eec41c698c91ad10ddf61f0853f2c031beb4c525",
    "src/tau2/domains/retail/tools.py": "d0a9afdd44dbb1e7b1b4d19e0acf8ba9e3c99db78f775383a4b63fe5b0ccf52a",
    "data/tau2/domains/retail/db.json": "413a65160adbdb5fde0ffc0015c49b6d70250b10c18128de169b597af7766765",
    "data/tau2/domains/retail/tasks.json": "8e03ebce7901bd6218e7a7dc3105faa9324091a68058f7fe61c65262868812e8",
    "data/tau2/domains/retail/policy.md": "2c9652afbce57d6e087768d37cda64d31c53d50b3e3225cfdb791bac66466467",
}


def main():
    DST.mkdir(parents=True, exist_ok=True)
    marker = DST / ".source-revision"
    if not marker.exists() and not all((DST / k).exists() for k in CHECKS):
        url = f"https://codeload.github.com/sierra-research/tau2-bench/tar.gz/{REV}"
        with (
            urlopen(url, timeout=120) as response,
            tarfile.open(fileobj=response, mode="r|gz") as archive,
        ):
            for member in archive:
                if not member.isfile():
                    continue
                name = member.name.split("/", 1)[-1]
                if name.startswith(
                    ("src/tau2/", "data/tau2/domains/retail/", "data/tau2/task_subsets/")
                ) or name in (PACK, "pyproject.toml", "LICENSE", "README.md"):
                    member.name = name
                    archive.extract(member, path=DST, filter="data")
    if not (DST / PACK).exists():
        # Earlier scripted-only checkouts do not include the user simulator language pack.
        url = f"https://raw.githubusercontent.com/sierra-research/tau2-bench/{REV}/{PACK}"
        with urlopen(url, timeout=30) as response:
            data = response.read(1_000_000)
        if hashlib.sha256(data).hexdigest() != CHECKS[PACK]:
            raise SystemExit("Unexpected digest for English language pack")
        (DST / PACK).parent.mkdir(parents=True, exist_ok=True)
        (DST / PACK).write_bytes(data)
    for relative, digest in CHECKS.items():
        if hashlib.sha256((DST / relative).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"Unexpected digest for {relative}. Check .data/tau2 and revision.")
    marker.write_text(REV, encoding="utf8")
    print("Verified", REV, "under", DST)


if __name__ == "__main__":
    main()
