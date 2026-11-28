"""Register the physical conditions before measuring faults on independent runners."""
import argparse
import json
import os
from pathlib import Path

from .combined_campaign import PROFILES
from .combined_faults import distinct_levels
from .live import save


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def subjects(system, profile, replicas, footprint):
    result = []
    for name, profiles in PROFILES.items():
        if system not in (name, "both"):
            continue
        for workload in profiles:
            if profile not in (workload, "all"):
                continue
            for count in (1, 2) if replicas == "both" else (int(replicas),):
                result.append({"system": name, "profile": workload, "replicas": count,
                               "footprint": "full" if name == "fineract" else footprint})
    if not result:
        raise ValueError("The selected system has no such workload profile")
    return result


def identity(row):
    return f"{row['system']}-{row['footprint']}-{row['profile']}-r{row['replicas']}"


def cell(row, role, condition, seed):
    base = identity(row)
    key = f"case-{role}-{base}"
    if role != "forecast":
        key += f"-{condition}-s{seed}"
    return {**{k: row[k] for k in ("system", "profile", "replicas", "footprint")}, "role": role,
            "condition": condition, "seed": seed, "artifact": key, "forecast_name": f"case-forecast-{base}"}


def emit(label, rows):
    if len(rows) > 256:
        raise ValueError("This matrix exceeds 256 Actions jobs. Dispatch a narrower named profile or replica regime.")
    if not os.environ.get("GITHUB_OUTPUT"):
        return
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fp:
        # A placeholder keeps the matrix valid when the entire job is gated off.
        value = json.dumps({"include": rows or [{"artifact": "empty", "role": "empty"}]}, separators=(",", ":"))
        fp.write(f"{label}={value}\n{label}_enabled={str(bool(rows)).lower()}\n")


def register(config, root, out, mode, count, cap, justification):
    if mode == "pilot":
        count, cap, looks = 2, 1, [1]
    else:
        if not justification.strip() or not (2 <= count <= 96 and 1 <= cap <= 24):
            raise ValueError("Confirmation requires a pilot-based sample rationale and explicit repeat counts")
        looks = [n for n in (4, 8) if n < cap] + [cap]
    # New confirmation uses different random masks and customer cohorts from the pilot.
    first_direct, first_validation = (101, 1) if mode == "pilot" else (1101, 201)
    direct_seeds = list(range(first_direct, first_direct + cap))
    validation_seeds = list(range(first_validation, first_validation + count))
    rows, direct, validation = [], [], []
    for subject in config:
        forecast = cell(subject, "forecast", "healthy", 9001)
        folder = root / forecast["artifact"]
        inventory = read(folder / "inventory.json") if (folder / "inventory.json").is_file() else {}
        qual = read(folder / "qualification.json") if (folder / "qualification.json").is_file() else {}
        n = len(inventory.get("slots", []))
        status = "qualified" if n and qual.get("status") == "pass" else (
            "unqualified" if qual.get("status") == "fail" else "unresolved")
        if n:
            levels = [(f"k{k}", fractions) for k, fractions in distinct_levels(n).items()]
        else:
            # An unavailable inventory cannot silently remove these nominal conditions.
            levels = [(f"fraction-{p}", [p / 100]) for p in (10, 30, 50, 70, 90)]
        if subject["replicas"] == 2:
            levels.append(("withdraw", []))
        for condition, fractions in levels:
            row = {**subject, "condition": condition, "nominal_fractions": fractions,
                   "slots": n or None, "status": status, "reason": qual.get("reason", "missing_qualification")}
            rows.append(row)
            if status == "qualified":
                direct.extend(cell(row, "direct", condition, seed) for seed in direct_seeds[:looks[0]])
                validation.extend(cell(row, "validation", condition, seed) for seed in validation_seeds)
    save(out / "matrix.json", {"mode": mode, "samples": count, "direct_seeds": direct_seeds,
         "validation_seeds": validation_seeds, "direct_looks": looks, "planned": rows,
         "rationale": justification if mode == "confirm" else "Two fresh validation deployments are the minimum to observe between-deployment variation; one separate direct probe per condition.",
         "resolution_per_1000": 10, "source_run": os.getenv("GITHUB_RUN_ID")})
    emit("direct", direct)
    emit("validation", validation)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fp:
            fp.write("looks=" + json.dumps(looks, separators=(",", ":")) + "\n")


def next_wave(seal_path):
    seal = read(seal_path)
    rows = [cell(row, "direct", row["condition"], seed) for row in seal["cells"] if row["continue"]
            for seed in row["next_seeds"]]
    emit("wave", rows)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("initial", "register"):
        p = commands.add_parser(action)
        p.add_argument("--system", choices=(*PROFILES, "both"), required=True)
        p.add_argument("--profile", default="all")
        p.add_argument("--replicas", choices=("both", "1", "2"), default="both")
        p.add_argument("--footprint", choices=("full", "slice"), default="full")
        if action == "register":
            p.add_argument("--input", type=Path, required=True)
            p.add_argument("--out", type=Path, required=True)
            p.add_argument("--mode", choices=("pilot", "confirm"), required=True)
            p.add_argument("--count", type=int, default=0)
            p.add_argument("--cap", type=int, default=0)
            p.add_argument("--rationale", default="")
    wave = commands.add_parser("next")
    wave.add_argument("--seal", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "next":
        return next_wave(args.seal)
    config = subjects(args.system, args.profile, args.replicas, args.footprint)
    if args.command == "initial":
        emit("forecast", [cell(row, "forecast", "healthy", 9001) for row in config])
    else:
        register(config, args.input, args.out, args.mode, args.count, args.cap, args.rationale)


if __name__ == "__main__":
    main()
