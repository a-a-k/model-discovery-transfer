"""Separate transient routing failures from a missing reservation dependency."""
import argparse
from collections import Counter, defaultdict
import json
import re
import subprocess
import threading
import time

from .campaign import precondition
from .combined_campaign import physical_contract, schedule, send_block
from .combined_faults import KUBE, invoke, stop, verify_stop
from .icse_rail_probe import CASES, SYSTEM
from .icse_replication import controlled_block, stable_inventory
from .icse_rounds import availability
from .live import EVIDENCE, RUNTIME, Load, read_client_events, require_actions, save
from .readiness import Registry

ORDER = "ts-order-service"
OTHER = "ts-order-other-service"
MASKS = {"same-six": CASES["archived-r3-k6-s15"][1], "one": [ORDER+"#2"],
         "other": [OTHER+"#1"], "sham": []}


def addresses(inventory):
    pods = json.loads(invoke([*KUBE, "get", "pods", "-o", "json"]))["items"]
    ips = {p["metadata"]["uid"]: p["status"]["podIP"] for p in pods}
    return {ips[s["uid"]]: s["id"] for s in inventory["slots"]}


def watch_registry(reg, slots, samples, done):
    while not done.is_set():
        row = {"at": time.time()}
        for svc in (ORDER, OTHER):
            try:
                response = reg.session.get(reg.url, params={"serviceName": svc, "healthyOnly": "true"}, timeout=2)
                response.raise_for_status()
                row[svc] = sorted({slots.get(h["ip"], "unknown") for h in response.json()["hosts"]
                                   if h.get("healthy") and h.get("enabled")})
            except (OSError, ValueError, KeyError) as exc:
                row[svc] = type(exc).__name__
        samples.append(row)
        done.wait(1)


def connections(lines, slots):
    # Count unique TCP opens per second. Linux 'any' can show a packet on multiple interfaces.
    # Keep peer labels only. An unanswered SYN alone does not identify a failed business request.
    opens, answers = {}, set()
    for line in lines:
        match = re.search(r"^([\d.]+).*?\bIP ([\d.]+)\.(\d+) > ([\d.]+)\.(\d+): Flags \[(S\.?)\]", line)
        if not match:
            continue
        when, src, sport, dst, dport, flags = match.groups()
        if flags == "S.":
            answers.add((dst, dport, src, sport))
        elif slots.get(dst, "").split("#")[0] in (ORDER, OTHER) and src in slots:
            opens.setdefault((src, sport, dst, dport), float(when))
    counts = Counter()
    for key, when in opens.items():
        src, _, dst, _ = key
        counts[(int(when), slots[src], slots[dst], key in answers)] += 1
    return [{"second": t, "from": src, "to": dst, "syn_ack": reply, "count": n}
            for (t, src, dst, reply), n in sorted(counts.items())]


def observe(load, label, batch, rows):
    result = availability(label, send_block(load, label, batch, rows))
    counts = defaultdict(Counter)
    for event in read_client_events(EVIDENCE/"blocks"/label/"client.jsonl"):
        if event.get("event") == "finish":
            counts[int(event["started_ms"]/1000)][f"{event['op']}/{event['status']}/{event['error_code']}/{event['ack']}"] += 1
    result["by_second"] = counts
    return result


def run(case, delay, repetition):
    require_actions()
    chosen = MASKS[case]
    path = EVIDENCE/"order-diagnostic.json"
    result = {"case": case, "delay": delay, "repetition": repetition, "chosen": chosen,
              "registry": [], "windows": {}, "complete": False}
    save(path, result)
    subprocess.run(["bash", "scripts/train-ticket.sh", "up", "full", "3"], check=True)
    batch = schedule(SYSTEM, "segment", "full")
    load = Load(SYSTEM, 801+repetition, f"diagnose-{repetition}")
    precondition(load)
    for i in (1, 2):
        controlled_block(load, batch, f"warm-{i}", i)
    time.sleep(60)
    rows = {label: physical_contract(load, label, batch, i)
            for i, label in enumerate(("healthy", "first", "late"), 3)}
    inventory = stable_inventory(SYSTEM, 3, 51)
    slots = addresses(inventory)
    reg = Registry(SYSTEM)
    done = threading.Event()
    thread = threading.Thread(target=watch_registry, args=(reg, slots, result["registry"], done), daemon=True)
    thread.start()
    log = RUNTIME/"handshakes.txt"
    targets = " or ".join("host "+ip for ip, slot in slots.items() if slot.split("#")[0] in (ORDER, OTHER))
    with log.open("w") as out:
        capture = subprocess.Popen(["sudo", "timeout", "360", "tcpdump", "-i", "any", "-nn", "-l", "-tt",
                                    "tcp[tcpflags] & tcp-syn != 0 and ("+targets+")"], stdout=out)
        try:
            result["windows"]["healthy"] = observe(load, "healthy", batch, rows["healthy"])
            if capture.poll() is not None:
                raise RuntimeError("Connection observer is unavailable")
            result["inject"] = time.time()
            before = stop(inventory, chosen) if chosen else verify_stop(inventory, [])
            result["removed"] = before["observed_at"]
            result["unready"] = {"before": before["unready_survivors"]}
            for label, offset in [("first", delay), ("late", 125)]:
                time.sleep(max(0, result["removed"]+offset-time.time()))
                result["windows"][label] = observe(load, label, batch, rows[label])
                result["unready"][label] = verify_stop(inventory, chosen, timeout=5)["unready_survivors"]
                print(case, delay, label, result["windows"][label]["http"], flush=True)
                save(path, result)
            result["complete"] = capture.poll() is None
        finally:
            done.set()
            thread.join(timeout=6)
            if capture.poll() is None:
                subprocess.run(["sudo", "kill", "-INT", str(capture.pid)], check=False)
                try:
                    capture.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    pass
            result["connections"] = connections(log.read_text().splitlines(), slots)
            save(path, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=MASKS)
    parser.add_argument("delay", type=int, choices=(0, 65))
    parser.add_argument("repetition", type=int)
    args = parser.parse_args()
    run(args.case, args.delay, args.repetition)
