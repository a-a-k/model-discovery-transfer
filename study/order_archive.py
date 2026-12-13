"""Partition the frozen predictions by the two Train Ticket order services."""
import argparse
from collections import Counter
import csv
from pathlib import Path

from .combined_campaign import frame
from .combined_faults import selected_ids
from .icse_rail_audit import models, replay
from .icse_rounds import frame_digest, read_state


def inspect(state, fitted):
    if str(state["forecast_run"]) != "46253238914" or str(state["campaign"]) != "46256390910":
        raise ValueError("Unrelated registration")
    for copies, level in ((1, "k5"), (3, "k6")):
        model = fitted[copies]
        inventory = model["inventory"]
        slots = frame(inventory)
        rows = [r for r in state["series"].values() if (r["replicas"], r["condition"]) == (copies, level)]
        if len(rows) != 25 or {r["seed"] for r in rows} != set(range(1, 26)):
            raise ValueError("Missing or duplicated series")
        for row in rows:
            if frame_digest(slots) != row["frame_sha256"] or len(row["rounds"]) != 250:
                raise ValueError(row["id"])
            for i, w in enumerate(row["rounds"], 1):
                chosen = w["chosen"]
                expected = selected_ids(inventory, level, f"icse-rounds/{row['seed']}/{i}")
                if chosen != expected or w["round"] != i:
                    raise ValueError((row["id"], i))
                decisions = replay(model, {"id": row["id"], "sample_frame": slots, "fault_mask": {"chosen": chosen}})
                observation = w["observed"]
                for op, n in (("search", 460), ("reserve", 115)):
                    codes = observation["codes"][op]
                    ok = sum(x for status, x in codes.items() if status.isdigit() and 100 <= int(status) < 500)
                    if sum(codes.values()) != n or abs(ok/n-observation["http"][op]) > 1e-9:
                        raise ValueError((row["id"], i, op))
                    yield {"replicas": copies, "level": level, "op": op, "reachable": int(decisions[op]["required_reachable"]),
                           "orders_stopped": sum(c.startswith("ts-order-service#") for c in chosen),
                           "other_stopped": int("ts-order-other-service#1" in chosen) if op == "reserve" else "any",
                           "seed": row["seed"], "n": n, "ok": ok, "timeout": codes.get("transport:1050", 0),
                           "unready": any(w[side]["unready_survivors"] for side in ("confirmed_before", "confirmed_after"))}


def summarize(items):
    counts = {}
    series = {}
    for row in items:
        key = tuple(row[c] for c in ("replicas", "level", "op", "reachable", "orders_stopped", "other_stopped"))
        c = counts.setdefault(key, Counter())
        series.setdefault(key, set()).add(row["seed"])
        c.update(windows=1, requests=row["n"], available=row["ok"], timeouts=row["timeout"],
                 zero_windows=int(row["ok"] == 0), all_timeout=int(row["n"] == row["timeout"]),
                 ready_both_ends=int(not row["unready"]),
                 all_timeout_ready=int(row["n"] == row["timeout"] and not row["unready"]))
    for key, c in sorted(counts.items()):
        yield dict(zip(("replicas", "level", "op", "reachable", "orders_stopped", "other_stopped"), key),
                   series=len(series[key]), **c, http_pct=round(100*c["available"]/c["requests"], 4),
                   signed_gap_pp=round(100*(key[3]*c["requests"]-c["available"])/(6250*575), 5))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("state", type=Path)
    parser.add_argument("graphs", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    groups = list(summarize(inspect(read_state(args.state), models(args.graphs))))
    with args.out.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=groups[0])
        writer.writeheader()
        writer.writerows(groups)
