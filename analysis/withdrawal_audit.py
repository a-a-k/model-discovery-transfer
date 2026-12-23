"""Recalculate withdrawal outcomes from cohort counts.

Python 3.11+, standard library, read-only. Run python withdrawal_audit.py.
The SQL sensitivity analysis is retrospective. Both audit times are measured
from the end of traffic. Neither audit dates a database commit. The archive
provides aggregate counts, so this script cannot validate individual requests.
"""

import csv
from math import comb, isclose
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1] / "results"
PAIRS = tuple("123456")
SQL20 = "no_ack_match_20s"
SQL150 = "no_ack_match_150s"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def index(folder, filename, *keys):
    path = ROOT / folder / (filename + ".csv")
    result = {}
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            key = tuple(row[k] for k in keys)
            check(key not in result, f"Duplicate key in {path.name} {key}")
            result[key] = row
    return result


def compare(row, **expected):
    """Validate derived values against the supplied aggregate summaries."""
    for key, value in expected.items():
        actual = row[key]
        if isinstance(value, (str, bool)):
            match = actual == str(value)
        else:
            match = isclose(float(actual), value, rel_tol=0, abs_tol=1e-8)
        check(match, f"{key} should be {value}, found {actual} in {row}")


def total(rows, field):
    return sum(int(r[field]) for r in rows)


def paired_test(gains, summary, median_field):
    # A tie is a non-win. Each comparison has two timing strata.
    wins = sum(g > 0 for g in gains)
    n = len(gains)
    compare(summary, wins=wins)
    if n != 6:
        compare(summary, adjusted_p="")
        print(f"  {wins}/{n} wins, incomplete set of pairs, test withheld")
        return
    p = sum(comb(n, i) for i in range(wins, n + 1)) / 2**n
    adjusted = min(1, 2 * p)
    compare(summary, adjusted_p=adjusted, **{median_field: median(gains)})
    if "one_sided_p" in summary:
        compare(summary, one_sided_p=p)
    print(f"  {wins}/{n} wins, median gain {median(gains):g}, adjusted p = {adjusted:g}")


def bank():
    folder = "bank-probe"
    windows = index(folder, "windows", "profile", "pair", "arm", "block", "op")
    summaries = index(folder, "totals", "profile", "arm", "operation")
    pairs = index(folder, "pairs", "profile", "pair")
    decisions = index(folder, "decisions", "profile")
    check(len(windows) == 96, "Expected 24 deployments with four rows each")
    fault = [row for key, row in windows.items() if key[3] == "fault"]
    n, linked, missing = (total(fault, k) for k in ("lost", "to_removed", "failed_unlinked"))
    check(n == linked + missing, "Check linkage of withdrawal losses")
    print(f"Gateway withdrawal losses: {linked}/{n} linked to the removed server, {missing} unlinked")
    print("Fineract losses per cohort and excess losses per 1,000")
    print("Interval  Budget   Read C/W  Deposit C/W   Excess")
    for phase, interval in (("regular", 1000), ("deadline", 2000)):
        decision = decisions[phase,]
        excess = {}
        for arm, budget in (("reference", interval), ("short", 108)):
            for pair in PAIRS:
                excess[arm, pair] = 0
            counts = []
            for operation, size in (("read-account", 4000), ("deposit", 1000)):
                control = [windows[phase, i, arm, "control", operation] for i in PAIRS]
                fault = [windows[phase, i, arm, "fault", operation] for i in PAIRS]
                for row in control + fault:
                    compare(row, offered=size, observed=size, interval=interval, budget=budget)
                    check(0 <= int(row["lost"]) <= size, f"Invalid bank losses {row}")
                for pair, c, w in zip(PAIRS, control, fault):
                    excess[arm, pair] += int(w["lost"]) - int(c["lost"])
                before, after = total(control, "lost"), total(fault, "lost")
                counts.append(f"{before}/{after}")
                compare(summaries[phase, arm, operation], complete_pairs=6, n=6 * size,
                        control=before, losses=after, to_removed=total(fault, "to_removed"),
                        after_down=total(fault, "failed_after_down"))
            values = [excess[arm, i] / 5 for i in PAIRS]  # 5,000 operations per cohort
            for pair, value in zip(PAIRS, values):
                compare(pairs[phase, pair], complete=True, **{arm: value})
            compare(decision, **{arm + "_per_1000": round(mean(values), 3)})
            print(f"{interval:5} ms {budget:4} ms  {counts[0]:>8}  {counts[1]:>11}  {mean(values):7.2f}")
        gains = [(excess["reference", i] - excess["short", i]) / 5 for i in PAIRS]
        for i, g in zip(PAIRS, gains):
            compare(pairs[phase, i], reduction=g)
        paired_test(gains, decision, "median_gain_per_1000")


def audit_horizons(phase, rows):
    """Compare stock and capped clients for the withdrawal cohorts."""
    differences = []
    for field in (SQL20, SQL150):
        differences.append([int(a[field]) - int(b[field])
                            for a, b in zip(rows["stock"], rows["bounded"])])
    before, after = differences
    switches = sum(a * b < 0 for a, b in zip(before, after))
    reversal = sum(before) * sum(after) < 0
    print(f"  {phase} SQL matches without timely confirmation, 20 s to 150 s after traffic")
    for arm, data in rows.items():
        changed = sum(int(row["new_match"]) > 0 for row in data)
        print(f"  {arm:9} {total(data, SQL20):3} to {total(data, SQL150):3}, "
              f"{total(data, 'new_match')} additional matches in {changed}/{len(data)} deployments")
    print(f"  Aggregate direction reversed = {reversal}, strict changes in {switches}/{len(before)} pairs")


def railway(study, arms, labels):
    folder = "booking-" + study
    data = index(folder, "outcomes", "phase", "pair", "arm", "window")
    pairs = index(folder, "pairs", "phase", "pair")
    phases = index(folder, "phases", "phase")
    settings = None
    if study != "repeat":
        filename = "settings" if study == "factor" else "paired-settings"
        settings = index(folder, filename, "phase", "arm")
    print(f"\nTrain Ticket, {study}. {labels}")
    print("Phase  Arm        Pairs  Bookings    C    W   W-C  SQL150  Search W")
    # Only control and fault count. Transition arrivals form a separate cohort.
    # The after_exclusion rows are subsets of the fault cohort.
    controls = {key[:3] for key in data if key[3] == "control"}
    faults = {key[:3] for key in data if key[3] == "fault"}
    expected = {(phase, i, arm) for phase in ("early", "late") for i in PAIRS for arm in arms}
    if study == "refresh":
        expected.remove(("late", "5", "stock"))
    check(controls == faults == expected, f"Unexpected measured deployments in {study}")
    for phase in ("early", "late"):
        complete = []
        for pair in PAIRS:
            both = all((phase, pair, arm) in faults for arm in arms)
            compare(pairs[phase, pair], complete=both)
            if both:
                complete.append(pair)
        n = len(complete)
        summary = phases[phase,]
        compare(summary, complete_pairs=n)
        losses = {}
        by_arm = {}
        for arm in arms:
            c = [data[phase, i, arm, "control"] for i in complete]
            w = [data[phase, i, arm, "fault"] for i in complete]
            by_arm[arm] = w
            for row in c + w:
                lost = int(row["lost"])
                compare(row, bookings=115, search_n=460, correct_by_2s_and_sql=115 - lost,
                        new_match=int(row[SQL150]) - int(row[SQL20]))
                check(0 <= int(row[SQL20]) <= int(row[SQL150]) <= lost <= 115,
                      f"Invalid booking counts {row}")
                check(float(row["audit_lag_s"]) >= 150, f"Premature final audit {row}")
            before, after = total(c, "lost"), total(w, "lost")
            sql, search = total(w, SQL150), total(w, "search_lost")
            booking_n = total(w, "bookings")
            print(f"{phase:6} {arm:9} {n:5} {booking_n:9} {before:4} {after:4} "
                  f"{after-before:5} {sql:7} {search:9}")
            if settings is not None:
                denominator = "booking_n" if study == "factor" else "n_per_window"
                compare(settings[phase, arm], deployments=n, pre_lost=before, post_lost=after,
                        excess=after - before, no_ack_order=sql, search_lost=search,
                        **{denominator: booking_n})
            if arm in (arms[0], arms[-1]):
                losses[arm] = []
                for i, pre, post in zip(complete, c, w):
                    x, y = int(pre["lost"]), int(post["lost"])
                    losses[arm].append(y - x)
                    compare(pairs[phase, i], **{arm + "_pre": x, arm + "_fault": y,
                                                arm + "_excess": y - x,
                                                arm + "_unconfirmed": int(post[SQL150])})
                if n == 6:
                    compare(summary, **{arm + "_post_lost": after, arm + "_excess": after - before,
                                        arm + "_no_ack_order": sql, arm + "_search_lost": search})
        gains = [x - y for x, y in zip(losses[arms[0]], losses[arms[-1]])]
        for pair, gain in zip(complete, gains):
            compare(pairs[phase, pair], reduction=gain, win=gain > 0)
        paired_test(gains, summary, "median_reduction")
        if study == "repeat":
            audit_horizons(phase, by_arm)


if __name__ == "__main__":
    bank()
    railway("repeat", ("stock", "bounded"), "Stock vs 2,000 ms")
    railway("factor", ("neither", "security", "preserve", "both"),
            "Clients set to 191 ms. Primary comparison = neither vs both")
    railway("refresh", ("stock", "bounded"), "Stock 30 s vs bounded 2 s, matched pairs only")
    print("\nC = intact losses. W = withdrawal losses. SQL150 counts unconfirmed orders.")
    print("The cohort files do not reconstruct DOWN times, protocol validity or target choices.")
    print("OK. Cohort totals, paired reductions and sign tests agree with the recorded summaries.")
