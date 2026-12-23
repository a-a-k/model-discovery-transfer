"""Verify the archived measurements and reproduce the offline comparisons."""

import argparse
import csv
import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ANALYSIS = ROOT / "analysis"
INPUTS = ANALYSIS / "inputs"
CHECKS = (
    ("Outage sets and paired outcomes", "check.py"),
    ("Structural predictions and service requirements", "replay_audit.py"),
    ("Search availability intervals", "search_interval.py"),
    ("Withdrawal outcomes and database observation times", "withdrawal_audit.py"),
    ("Order Other validation and sensitivity checks", "followup_check.py"),
)


def verify_assets():
    with (ANALYSIS / "release-inputs.csv").open(encoding="utf-8", newline="") as stream:
        manifest = list(csv.DictReader(stream))
    paths = sorted(p for p in INPUTS.rglob("*") if p.is_file())
    if len(manifest) != 5 or len(paths) != len(manifest):
        raise SystemExit("Expected exactly five release assets")
    expected = {(r["asset_name"], int(r["bytes"]), r["sha256"]) for r in manifest}
    for path in paths:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        key = (path.name, path.stat().st_size, digest)
        if key not in expected:
            raise SystemExit(f"Unexpected asset or checksum mismatch: {path.relative_to(ROOT)}")
        expected.remove(key)
    print("Verified five release assets by size and SHA-256.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verbose", action="store_true", help="Show individual measurements and test statistics")
    args = parser.parse_args()
    if sys.version_info < (3, 11) or not __debug__:
        raise SystemExit("Use Python 3.11 or later with assertions enabled.")
    verify_assets()
    for title, filename in CHECKS:
        cmd = [sys.executable, "-B", "-X", "utf8", str(ANALYSIS / filename)]
        if filename == "followup_check.py":
            cmd.append(str(INPUTS / "train-ticket" / "results.json"))
        run = subprocess.run(cmd, cwd=ANALYSIS, stdout=None if args.verbose else subprocess.PIPE)
        if run.returncode:
            if run.stdout:
                sys.stdout.buffer.write(run.stdout)
            raise SystemExit(f"Failed: {filename} (exit {run.returncode})")
        print(f"PASS  {title}", flush=True)


if __name__ == "__main__":
    main()
