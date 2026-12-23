"""Independent structural checks and retrospective sensitivity analysis.

Use Python 3.11+ (standard library, assertions enabled) in the analysis directory.
    python replay_audit.py

Inputs: models.json and windows.csv.gz. No network, simulator or live runs.
All calculations use the recorded operation counts. The alternative booking
target was identified after inspection of these data. It is not a new forecast
evaluated on fresh observations. 'Present' means not selected for removal.
"""
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from fractions import Fraction
import gzip
import json
from math import comb, sqrt
from pathlib import Path
from statistics import mean, stdev

HERE = Path(__file__).resolve().parent
OTHER = "ts-order-other-service"
ORDER = "ts-order-service"
TRAIN = "train-ticket"
T_975_24 = 2.063898561628  # central 95% Student interval with 24 df
FLAGS = ("ready_start", "ready_end", "restore_time_known", "first_probe_ok")


def reachable(operation, present, required):
    """Check the original directed graph restricted to present services."""
    entry = operation["predicate"]["entry_service"]
    seen = {entry} & present
    while True:
        new = {y for x, y in operation["edges"] if x in seen and y in present} - seen
        if not new:
            return required <= seen  # required includes entry
        seen.update(new)


@dataclass
class Rule:
    operation: dict
    required: set
    n: int  # physical instances
    r: int  # replicas of the varied service
    a: int  # required singletons, excluding that service

    def exact(self, k):
        """Uniform k-subsets: lose j replicas, no required singleton."""
        u = self.n - self.a - self.r
        count = sum(comb(self.r, j) * comb(u, k - j)
                    for j in range(min(k + 1, self.r)))
        return Fraction(count, comb(self.n, k))

    def replay(self, present):
        result = reachable(self.operation, present, self.required)
        assert result == (self.required <= present)
        return int(result)


def build_rule(operation, slots, varied, r, add_other=False):
    p = operation["predicate"]
    required = set(p["mandatory_targets"]) | {p["entry_service"]}
    if add_other:
        required.add(OTHER)
    # Necessity follows from the predicate. For sufficiency, exhibit all
    # paths inside the induced graph on required vertices alone. Adding
    # optional vertices cannot destroy any of those paths.
    assert reachable(operation, required, required)
    counts = Counter(slots)
    assert varied in required and counts[varied] == r
    assert all(counts[s] == 1 for s in required - {varied})
    return Rule(operation, required, len(slots), r, len(required) - 1)


def prepare():
    models = json.loads((HERE / "models.json").read_text(encoding="utf8"))
    result = {}
    for system, query, write, varied in [
        ("fineract", "read-account", "deposit", "fineract"),
        (TRAIN, "search", "reserve", ORDER),
    ]:
        for r in [1, 3]:
            model = models[f"{system}-r{r}-model"]
            slots = [v for _, v in sorted(model["frame"])]
            ops = model["operations"]
            rules = [build_rule(ops[o], slots, varied, r) for o in (query, write)]
            if system == TRAIN:
                assert OTHER not in rules[1].required and slots.count(OTHER) == 1
                rules.append(build_rule(ops[write], slots, varied, r, True))
            # Requiring all endpoints of the recorded synchronous edges
            # adds only Order Other, and only for the two booking models.
            for rule in (rules[0], rules[-1]):
                endpoints = {v for edge in rule.operation["edges"] for v in edge}
                assert rule.required == endpoints
            result[system, r] = slots, rules
    return result


@dataclass
class Counts:
    n: int = 0
    zeros: int = 0
    writes: int = 0
    queries: int = 0
    query_windows: int = 0

    def add(self, q, w):
        self.n += 1
        self.zeros += int(w == 0)
        self.writes += w
        self.queries += q
        self.query_windows += int(q > 0)


def analyse(models):
    # Per-series totals in request units preserve the 4:1 weights exactly.
    series = defaultdict(lambda: defaultdict(Counter))
    totals = Counter()
    groups = defaultdict(Counts)
    with gzip.open(HERE / "windows.csv.gz", "rt", encoding="ascii") as stream:
        for row in csv.DictReader(stream):
            system = row["system"]
            r, k, seed, i = (int(row[c]) for c in ("r", "k", "seed", "round"))
            slots, rules = models[system, r]
            mask = int(row["mask"], 16)
            assert 0 <= mask < (1 << len(slots)) and mask.bit_count() == k
            present = {v for j, v in enumerate(slots) if not (mask >> j & 1)}
            gq, gw = (rule.replay(present) for rule in rules[:2])
            q = int(row["query_http_ok"])
            w = int(row["write_http_ok"])
            unit = 115 if system == TRAIN else 1000
            assert 0 <= q <= 4 * unit and 0 <= w <= unit
            for g, ok in ((gq, q), (gw, w)):
                totals["operations"] += 1
                totals["admitted"] += g
                totals["empty_admitted"] += int(g and ok == 0)
                totals["nonempty_rejected"] += int(not g and ok > 0)
            alt = gw
            if system == TRAIN:
                alt = rules[2].replay(present)
                assert alt == int(gw and OTHER in present)
                if gw:
                    scopes = ["pooled", f"r{r} k{k}"]
                    stopped = sum(v == ORDER and (mask >> j & 1)
                                  for j, v in enumerate(slots))
                    if (r, k) == (3, 6) and stopped == 0:
                        scopes.append("r3 k6 all Order present")
                    filters = ["all"]
                    if all(row[c] == "1" for c in FLAGS):
                        filters.append("clean")
                    for scope in scopes:
                        for label in filters:
                            for status in ("original", "retained" if alt else "removed"):
                                groups[scope, label, status].add(q, w)
            s = series[system, r, k][seed]
            assert i == s["n"] + 1
            s["n"] += 1
            s["attempts"] += 5 * unit
            s["live"] += q + w
            s["original"] += (4 * gq + gw) * unit
            s["alternative"] += (4 * gq + alt) * unit
    assert len(series) == 18 and totals["operations"] == 225000
    assert all(len(group) == 25 and all(s["n"] == 250 for s in group.values())
               for group in series.values())
    return series, totals, groups


def report_series(models, series, alternative=False):
    field = "alternative" if alternative else "original"
    print(f"\n{field.capitalize()} structural rule, 4:1 mixture")
    print("Q = exact probability, M = replay, L = observed; all in percent.")
    print("M-L and paired 95% Student intervals in percentage points (25 series).")
    print("A dash indicates a constant sample. No multiplicity adjustment.")
    print("System         r   k           Q          M          L       M-L   95% interval")
    for (system, r, k), observations in sorted(series.items()):
        if alternative and system != TRAIN:
            continue
        rules = models[system, r][1]
        write = rules[-1] if alternative else rules[1]
        exact = (4 * rules[0].exact(k) + write.exact(k)) / 5
        m = [100 * s[field] / s["attempts"] for s in observations.values()]
        live = [100 * s["live"] / s["attempts"] for s in observations.values()]
        diff = [x - y for x, y in zip(m, live)]
        gap = mean(diff)
        h = T_975_24 * stdev(diff) / sqrt(len(diff))
        ci = f"[{gap-h:.5f}, {gap+h:.5f}]" if h else "-"
        print(f"{system:13} {r:2} {k:3} {float(100*exact):11.8g} "
              f"{mean(m):10.5f} {mean(live):10.5f} {gap:9.5f}   {ci}")


def main():
    if not __debug__:
        raise SystemExit("Run Python without -O to enable checks.")
    models = prepare()
    series, totals, groups = analyse(models)
    print("Induced paths checked for eight original and two alternative rules.")
    print("Graph and required-service presence agreed on every recorded mask.")
    print("Original operation windows:", totals["operations"])
    print("Rejected:", totals["operations"] - totals["admitted"],
          "with any successful response:", totals["nonempty_rejected"])
    print("Admitted:", totals["admitted"],
          "with no successful response:", totals["empty_admitted"])
    report_series(models, series)
    report_series(models, series, True)
    print("\nTrain Ticket booking windows admitted by the original predicate.")
    print("Removed = Order Other stopped; retained = Order Other present.")
    print("For each scope, original = removed + retained. Scopes overlap.")
    print("Clean requires both readiness checks, known recovery time and first probe OK.")
    print("Zero = no successful booking HTTP response. Qwin = any search HTTP success.")
    print("Scope                   Filter Rule         n Zero   Booking OK / total"
          "    Search OK / total  Qwin")
    for scope, label in sorted({(s, f) for s, f, _ in groups}):
        for status in ("original", "removed", "retained"):
            b = groups[scope, label, status]
            print(f"{scope:23} {label:6} {status:8} {b.n:5} {b.zeros:4} "
                  f"{b.writes:11} / {115*b.n:<7} {b.queries:10} / {460*b.n:<7} "
                  f"{b.query_windows:4}")


if __name__ == "__main__":
    main()
