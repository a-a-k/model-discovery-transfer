"""Measure the healthy capacity bracket on a single GitHub-hosted deployment."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from fractions import Fraction
import math
from pathlib import Path
import subprocess
import threading
import time

from .campaign import precondition, read
from .live import EVIDENCE, OPERATIONS, Load, read_client_events, require_actions, save
from .readiness import Registry, wait


DEADLINE = 2
USERS = 16


def duration(rate):
    # Whole seconds and a whole number of 80/20 groups, including fractional target rates.
    rate = Fraction(rate)
    multiple = rate.denominator*5 // math.gcd(rate.numerator, 5)
    return multiple * math.ceil(max(30, 500 / rate) / multiple)


def summarize(offered, events, outcomes, ops, elapsed):
    starts = {e["id"] for e in events if e.get("event") == "start"}
    finishes = {e["id"]: e for e in events if e.get("event") != "start"}
    verdicts = {r["id"]: r["outcome"] for r in outcomes}
    results = {}
    for op in ops:
        ids = {r["id"] for r in offered if r["op"] == op}
        done = [finishes[i] for i in ids if i in finishes]
        latency = sorted(r["elapsed_ms"] for r in done)
        correct = sum(verdicts.get(i) is True for i in ids)
        results[op] = {"offered":len(ids),"started":len(ids & starts),"completed":len(done),
            "completed_by_2s":sum(r["status"] != 0 and r["elapsed_ms"] <= 2000 for r in done),
            "timeouts":sum(bool(r.get("timed_out")) for r in done),
            "correct_by_2s":correct,"correct_fraction":correct/len(ids),
            "unknown_audited_outcomes":sum(verdicts.get(i) is None for i in ids & finishes.keys()),
            "p95_ms":latency[math.ceil(.95*len(latency))-1] if latency else None,
            "started_per_second":len(ids & starts)/elapsed,
            "client_status":dict(Counter(str(r["status"]) for r in done))}
    return results


def schedule_evidence(events):
    starts = [e for e in events if e.get("event") == "start"]
    if not starts:
        return {"observed_start_rate":None,"max_start_delay_ms":None,"p95_start_delay_ms":None,"starts_by_second":{}}
    lag = sorted(max(0,e["started_ms"]-e["scenario_start_ms"]-e["planned_offset_ms"]) for e in starts)
    first = min(e["started_ms"] for e in starts)
    last = max(e["started_ms"] for e in starts)
    return {"observed_start_rate":1000*(len(starts)-1)/(last-first) if last>first else None,
            "first_start_ms":first,"last_start_ms":last,"max_start_delay_ms":lag[-1],
            "p95_start_delay_ms":lag[math.ceil(.95*len(lag))-1],"starts_by_second":dict(sorted(Counter(
                (e["started_ms"]-e["scenario_start_ms"])//1000 for e in starts).items()))}


def classify_stage(block, operations, samples, replicas, audit_verified, schedule):
    if block.get("generator_exit"):
        return "unresolved", "generator_exited_unsuccessfully"
    if block["generator_dropped"] or block["started"] != block["offered"] or block["completed"] != block["started"]:
        return "unresolved", "generator_shortfall_or_missing_client_events"
    if schedule["max_start_delay_ms"] is None or schedule["max_start_delay_ms"] > 1000*DEADLINE:
        return "unresolved", "generator_schedule_unobserved_or_more_than_2s_late"
    if not samples or any(s["ready"] != replicas for s in samples):
        return "unresolved", "replica_readiness_changed_or_unobserved"
    if not audit_verified or any(r["unknown_audited_outcomes"] for r in operations.values()):
        return "unresolved", "sql_or_read_fixture_unverified"
    if all(100*r["correct_by_2s"] >= 99*r["offered"] for r in operations.values()):
        return "pass", "both_operations_meet_objective"
    return "fail", "observed_business_objective_violation_bottleneck_unresolved"


def snapshot(registry, done, records):
    while not done.is_set():
        row = {"at":time.time(),"ready":None}
        try:
            row["ready"] = registry.count()
        except (OSError, ValueError, KeyError) as error:
            row["readiness_error"] = type(error).__name__
        row["cpu_ticks"] = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
        row["memory_available_kib"] = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                                                   if line.startswith("MemAvailable:")))
        for resource in ("cpu", "memory", "io"):
            pressure = Path("/proc/pressure")/resource
            if pressure.exists():
                row[resource+"_pressure"] = pressure.read_text().splitlines()
        records.append(row)
        done.wait(2)


def service_snapshot(system, folder, label):
    if system == "fineract":
        command = ["docker","stats","--no-stream","--format","{{json .}}"]
    else:
        command = ["bash","-c",'export KUBECONFIG="$PWD/.run/kubeconfig"; '
                   'node=$(kubectl get node -o jsonpath="{.items[0].metadata.name}"); '
                   'kubectl get --raw "/api/v1/nodes/$node/proxy/stats/summary"']
    with (folder/f"services-{label}.txt").open("w") as output:
        try:
            subprocess.run(command, stdout=output, stderr=subprocess.STDOUT, timeout=12, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            output.write(type(error).__name__+"\n")


def oom_kills():
    return next((int(line.split()[1]) for line in Path("/proc/vmstat").read_text().splitlines()
                 if line.startswith("oom_kill ")), None)


def read_fixture(load, travel_date):
    if load.system == "fineract":
        sql = f"select account_balance_derived from m_savings_account where id={load.fixtures.read_account}"
        expected = load.fixtures.expected_balance
    else:
        # The configured timetable is static. The live client checks the requested day's search result.
        sql = "select count(*) from trip where trip.number='1234' and train_type_name='GaoTieOne'"
        expected = 1
    try:
        raw = subprocess.check_output(["bash",f"scripts/{load.system}.sh","sql",sql],text=True,timeout=30)
        return {"verified":float(raw.strip()) == expected,"value":raw.strip(),"date":travel_date}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return {"verified":False,"error":type(error).__name__,"date":travel_date}


def rung(load, replicas, rate, number, budget_end, *, seconds=None, ticket_users=None):
    seconds = duration(rate) if seconds is None else seconds
    offered = Fraction(rate)*seconds
    if offered.denominator != 1 or offered < 500 or offered % 5:
        raise ValueError("The load window must schedule at least 500 attempts in exact 80/20 groups")
    offered_count = int(offered)
    rate = float(rate)
    label = f"load-{number}"
    folder = EVIDENCE/"blocks"/label
    travel_date = (date.fromisoformat(load.fixtures.date)+timedelta(days=number)).isoformat() \
        if load.system == "train-ticket" else None
    # Allow the k6 tail, SQL reconciliation, and job cleanup to finish before the workflow deadline.
    prepare_end = budget_end-seconds-180
    if time.monotonic() >= prepare_end:
        return {"rate":rate,"status":"unresolved","reason":"runner_time_budget"}
    started = time.monotonic()
    ticket_user_count = None
    try:
        if load.system == "train-ticket":
            customers = []
            customer_count = USERS if ticket_users is None else int(ticket_users)
            if customer_count < 1:
                raise ValueError("Train Ticket user pool must contain at least one customer")
            ticket_user_count = customer_count
            for index in range(customer_count):
                if time.monotonic() >= prepare_end:
                    raise TimeoutError("User pool preparation exhausted its time budget")
                customers.append(load.fixtures.register_ticket_user(f"{label}/{index}"))
            load.fixtures.ticket_pool = customers
        rows = load.prepare(label,offered_count,travel_date=travel_date,until=prepare_end)
        if load.system == "fineract":
            deposit_accounts = {row["account"] for row in rows if row["op"] == "deposit"}
            if len(rows) != offered_count or len(deposit_accounts) != offered_count//5 or load.fixtures.read_account in deposit_accounts:
                raise ValueError("Fineract fixtures did not provide a distinct account for each deposit")
    except TimeoutError:
        return {"rate":rate,"status":"unresolved","reason":"fixture_preparation_time_budget",
                "fixture_seconds":time.monotonic()-started}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        return {"rate":rate,"status":"unresolved","reason":"fixture_preparation_failed",
                "fixture_seconds":time.monotonic()-started,"error_type":type(error).__name__,"error":str(error)[:300]}
    fixture_seconds = time.monotonic()-started
    if time.monotonic() >= prepare_end:
        return {"rate":rate,"status":"unresolved","reason":"fixture_preparation_time_budget",
                "fixture_seconds":fixture_seconds}
    before = read_fixture(load,travel_date)
    if not before["verified"]:
        return {"rate":rate,"status":"unresolved","reason":"read_fixture_sql_unverified","read_fixture":before}
    try:
        wait(load.system,replicas,timeout=min(120,max(1,prepare_end-time.monotonic())))
    except RuntimeError as error:
        return {"rate":rate,"status":"unresolved","reason":"target_replica_count_unverified_before_load",
                "fixture_seconds":fixture_seconds,"error":str(error)}
    if time.monotonic() >= prepare_end:
        return {"rate":rate,"status":"unresolved","reason":"runner_time_budget"}
    registry = Registry(load.system)
    samples = []
    done = threading.Event()
    # A VU can be occupied through the 2 s deadline. Reserve 25% extra for generator work.
    vus = max(12, math.ceil(2.5*rate))
    instrument = {"record_starts":True,"preallocated":vus,"max_vus":vus}
    resource_dir = EVIDENCE/"resources"/label
    resource_dir.mkdir(parents=True,exist_ok=True)
    service_snapshot(load.system,resource_dir,"before")
    oom_before = oom_kills()
    with ThreadPoolExecutor(max_workers=1) as pool:
        monitor = pool.submit(snapshot,registry,done,samples)
        try:
            block = load.run(label,seconds,rate,DEADLINE,rows,defer=True,instrumentation=instrument)
        finally:
            done.set()
            save(resource_dir/"runner-samples.json",samples)
        monitor.result()
    oom_after = oom_kills()
    service_snapshot(load.system,resource_dir,"after")
    outcomes = load.reconcile(label)
    after = read_fixture(load,travel_date)
    save(folder/"read-fixture-sql.json",{"before":before,"after":after})
    offered = read(folder/"offered.json")
    events = read_client_events(folder/"client.jsonl")
    ops = summarize(offered,events,outcomes,OPERATIONS[load.system],seconds)
    schedule = schedule_evidence(events)
    audit = read(folder/"audit.json")
    write_op = OPERATIONS[load.system][1]
    audit_complete = all(audit.get(r["id"],{}).get("effect") is not None for r in offered if r["op"] == write_op)
    status, reason = classify_stage(block,ops,samples,replicas,after["verified"] and audit_complete,schedule)
    if oom_before is not None and oom_after is not None and oom_after>oom_before:
        status, reason = "unresolved", "host_oom_kill_during_traffic"
    if status == "fail" and load.system == "train-ticket" and any(
        e.get("reason") in ("Seat Not Enough", "Too much order in last one hour or too much valid order") for e in events
    ):
        status, reason = "unresolved", "train_ticket_fixture_seat_or_account_limit"
    return {"rate":rate,"status":status,"reason":reason,"seconds":seconds,"fixture_seconds":fixture_seconds,
            "ticket_users":ticket_user_count,"unique_reservation_contacts":sum(r["op"] == "reserve" for r in rows),
            "started_per_second":block["started"]/seconds,"dropped":block["generator_dropped"],
            "operations":ops,"block":label,"travel_date":travel_date,"vus":vus,"schedule":schedule,
            "observed_ready_counts":dict(Counter(str(s["ready"]) for s in samples)),
            "host_oom_kills_before":oom_before,"host_oom_kills_after":oom_after}


def choose_boundary(records):
    good = [r["rate"] for r in records if r["status"] == "pass"]
    low = max(good,default=None)
    bad = {r["rate"] for r in records if r["status"] == "fail"}
    return low, 2*low if low is not None and 2*low in bad else None


def qualify(system, replicas, phase, epoch_end, candidates=None):
    budget_end = time.monotonic()+epoch_end-time.time()
    path = EVIDENCE/f"{phase}.json"
    report = {"system":system,"replicas":replicas,"phase":phase,"rungs":[],"status":"running",
              "ticket_users":USERS if system == "train-ticket" else None}
    def checkpoint():
        temporary = path.with_suffix(".tmp")
        save(temporary,report)
        temporary.replace(path)

    checkpoint()
    if phase == "confirm" and (not candidates or any(r is None for r in candidates)):
        report["status"] = "no_candidate_pair"
        checkpoint()
        return
    try:
        load = Load(system,1 if phase == "explore" else 2,f"capacity-{phase}-{replicas}")
        precondition(load)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="fixture_or_startup_failure",error_type=type(error).__name__)
        checkpoint()
        raise
    # An inconclusive first rung only censors the scan. Search downward after a real business failure.
    rate = candidates[0] if phase == "confirm" else 4
    descending = False
    while True:
        number = len(report["rungs"])+1
        try:
            record = rung(load,replicas,rate,number,budget_end)
        except TimeoutError:
            record = {"rate":rate,"status":"unresolved","reason":"fixture_preparation_time_budget"}
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            record = {"rate":rate,"status":"unresolved","reason":"fixture_generator_or_infrastructure_error",
                      "error_type":type(error).__name__}
            print(f"Capacity rung {rate} stopped with {type(error).__name__}",flush=True)
        report["rungs"].append(record)
        report["low"], report["high"] = choose_boundary(report["rungs"])
        checkpoint()
        ratios = ", ".join(f"{name} {data['correct_by_2s']}/{data['offered']} p95={data['p95_ms']}ms"
                           for name,data in record.get("operations",{}).items())
        print(f"{system}/{replicas} {phase} {rate:g} ops/s: {record['status']} ({record['reason']}); "
              f"started={record.get('started_per_second')}, observed={record.get('schedule',{}).get('observed_start_rate')}; {ratios}",
              flush=True)
        if phase == "confirm":
            if number == 2 or record["status"] == "unresolved":
                break
            rate = candidates[1]
        elif report["high"] is not None or record["status"] == "unresolved":
            break
        else:
            descending = descending or record["status"] == "fail"
            rate = rate/2 if descending else rate*2
    report["status"] = "bracket_observed" if report["high"] is not None else report["rungs"][-1]["reason"]
    checkpoint()


if __name__ == "__main__":
    require_actions()
    parser = argparse.ArgumentParser()
    parser.add_argument("phase",choices=["explore","confirm"])
    parser.add_argument("--system",choices=OPERATIONS,required=True)
    parser.add_argument("--replicas",type=int,choices=[2,3],required=True)
    parser.add_argument("--deadline-at",type=int,required=True)
    parser.add_argument("--candidate",type=Path)
    args = parser.parse_args()
    candidates = None
    if args.candidate and args.candidate.is_file():
        source = read(args.candidate)
        if (source["system"],source["replicas"],source["phase"]) != (args.system,args.replicas,"explore"):
            raise ValueError("Wrong exploration artifact")
        candidates = [source.get("low"),source.get("high")]
    qualify(args.system,args.replicas,args.phase,args.deadline_at,candidates)
