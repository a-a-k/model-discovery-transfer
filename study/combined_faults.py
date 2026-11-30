"""Select a fixed number of replica slots on an isolated Actions deployment."""
from collections import Counter, defaultdict
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import random
import subprocess
import time

from .live import RUNTIME, require_actions


FRACTIONS = tuple(Fraction(p, 10) for p in (1, 3, 5, 7, 9))
COMPOSE = ["docker", "compose", "-f", "deploy/fineract/compose.yaml"]
KUBE = ["kubectl", "-n", "transfer"]


def distinct_levels(n):
    if n < 1:
        raise ValueError("A random-outage curve needs a nonempty physical inventory")
    result = {}
    for fraction in FRACTIONS:
        result.setdefault(math.ceil(n * fraction), []).append(float(fraction))
    return result


def named_slot(system):
    return {"fineract": "api2", "train-ticket": "ts-order-service#2"}[system]


def selected_ids(inventory, condition, seed):
    ids = sorted(slot["id"] for slot in inventory["slots"])
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate slot in the healthy inventory")
    if condition == "withdraw":
        target = named_slot(inventory["system"])
        if inventory["replicas"] != 2 or target not in ids:
            raise ValueError("Withdrawal requires the declared second target slot")
        return [target]
    if not condition.startswith("k") or not condition[1:].isdigit():
        raise ValueError(f"Unknown intervention {condition}")
    k = int(condition[1:])
    if k not in distinct_levels(len(ids)):
        raise ValueError("Fault count is outside the registered curve")
    # Within one campaign a single random permutation couples the severity levels.
    # For every k, its first k entries are a uniform sample without replacement.
    draw = random.Random(f"combined-v1/{inventory['system']}/{inventory['replicas']}/{seed}")
    draw.shuffle(ids)
    return sorted(ids[:k])


def invoke(command, timeout=120):
    require_actions()
    env = {**os.environ, "KUBECONFIG": str((RUNTIME / "kubeconfig").resolve())}
    return subprocess.check_output(command, env=env, timeout=timeout, text=True).strip()


def compose_command(replicas):
    return [*COMPOSE, "-f", "deploy/fineract/capacity.yaml"] if replicas == 3 else COMPOSE


def compose_state(replicas=2):
    raw = invoke([*compose_command(replicas), "ps", "--all", "--format", "json"])
    rows = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.splitlines() if line]
    running = {r["Service"]: r["ID"] for r in rows if r["State"] == "running" and r["Service"] != "collector"}
    if set(running) - {"api1", "api2", "api3", "gateway", "db"}:
        raise ValueError("Unexpected Fineract data-plane service in the experiment project")
    return running


def kube_state(*, diagnostics=False):
    """Keep every application, broker, registry and database in the eligible frame."""
    deployments = json.loads(invoke([*KUBE, "get", "deployment", "-o", "json"]))["items"]
    counts = {d["metadata"]["name"]: d["spec"]["replicas"] for d in deployments
              if d["metadata"]["name"] != "skywalking"}
    pods = defaultdict(list)
    for pod in json.loads(invoke([*KUBE, "get", "pods", "-o", "json"]))["items"]:
        meta = pod["metadata"]
        service = meta.get("labels", {}).get("app")
        if service == "skywalking" or pod["status"]["phase"] in ("Succeeded", "Failed"):
            continue
        if service not in counts:
            raise ValueError(f"Pod {meta['name']} has no matching registered deployment")
        ready = any(c["type"] == "Ready" and c["status"] == "True"
                    for c in pod["status"].get("conditions", []))
        entry = {"pod": meta["name"], "uid": meta["uid"],
                 "terminating": bool(meta.get("deletionTimestamp")), "ready": ready}
        if diagnostics and not ready:
            status = pod["status"]
            entry["phase"] = status["phase"]
            entry["reason"] = status.get("reason")
            entry["containers"] = [{"name": c["name"], "restarts": c.get("restartCount", 0),
                                    "waiting": c.get("state", {}).get("waiting", {}).get("reason"),
                                    "last_exit": c.get("lastState", {}).get("terminated", {}).get("reason")}
                                   for c in status.get("initContainerStatuses", []) + status.get("containerStatuses", [])]
        pods[service].append(entry)
    return counts, pods


def capture(system, replicas):
    require_actions()
    slots = []
    if system == "fineract":
        running = compose_state(replicas)
        required = {"db", "gateway"} | {f"api{i}" for i in range(1, replicas+1)}
        if set(running) != required:
            raise ValueError(f"Unexpected running Compose inventory: {sorted(running)}")
        for slot, identity in sorted(running.items()):
            slots.append({"id": slot, "service": "fineract" if slot.startswith("api") else slot,
                          "uid": identity})
    elif system == "train-ticket":
        counts, pods = kube_state()
        if counts.get("ts-order-service") != replicas:
            raise ValueError("Wrong initial order-service replica count")
        for name, count in sorted(counts.items()):
            available = sorted(pods[name], key=lambda p: p["uid"])
            if len(available) != count or any(p["terminating"] or not p["ready"] for p in available):
                raise ValueError(f"Initial physical inventory is unstable at {name}")
            for i, pod in enumerate(available, 1):
                slots.append({"id": f"{name}#{i}", "service": name, "pod": pod["pod"], "uid": pod["uid"]})
    else:
        raise ValueError(f"Unknown study system {system}")
    inventory = {"system": system, "replicas": replicas, "slots": slots}
    if system == "train-ticket":
        service = json.loads(invoke([*KUBE, "get", "service", "tsdb", "-o", "json"]))
        spec = service["spec"]
        if (service["metadata"]["namespace"] != "transfer" or spec.get("selector") != {"app": "tsdb"}
                or "tsdb" not in counts or not spec.get("clusterIP") or spec["clusterIP"] == "None"
                or not any(port["port"] == 3306 and port.get("protocol", "TCP") == "TCP" for port in spec["ports"])):
            raise ValueError("Train Ticket MySQL Service does not match the observed deployment")
        inventory["mysql_service"] = {"id": "tsdb", "address": spec["clusterIP"], "port": 3306,
                                      "uid": service["metadata"]["uid"]}
    return inventory


def verify_stop(inventory, chosen, timeout=120):
    """Verify which instances stopped. Unhealthy surviving instances are diagnostic evidence."""
    wanted = {s["uid"] for s in inventory["slots"] if s["id"] in chosen}
    survivors = {s["uid"] for s in inventory["slots"] if s["id"] not in chosen}
    until = time.monotonic() + timeout
    while True:
        if inventory["system"] == "fineract":
            alive = set(compose_state(inventory["replicas"]).values())
            unready = []
        else:
            _, pods = kube_state()
            present = [p for group in pods.values() for p in group]
            alive = {p["uid"] for p in present}
            unready = sorted(p["pod"] for p in present if not p["ready"])
        if not (alive & wanted) and alive == survivors:
            return {"observed_at": time.time(), "absent": sorted(wanted), "alive": sorted(alive),
                    "unready_survivors": unready}
        if time.monotonic() >= until:
            raise RuntimeError(f"Actual stopped instances disagree with registered mask: missing survivors "
                               f"{sorted(survivors-alive)}, unexpected present {sorted(alive-survivors)}")
        time.sleep(2)


def stop(inventory, chosen):
    require_actions()
    selected = set(chosen)
    slots = inventory["slots"]
    if not selected or not selected <= {s["id"] for s in slots}:
        raise ValueError("Outage target is outside this captured deployment")
    if inventory["system"] == "fineract":
        invoke([*compose_command(inventory["replicas"]), "stop", "-t", "0", *sorted(selected)])
    else:
        targets = Counter(s["service"] for s in slots if s["id"] in selected)
        counts = Counter(s["service"] for s in slots)
        for name, number in targets.items():
            if number < counts[name]:
                for s in slots:
                    if s["service"] == name:
                        cost = "-1000" if s["id"] in selected else "1000"
                        invoke([*KUBE, "annotate", "pod", s["pod"],
                                "controller.kubernetes.io/pod-deletion-cost=" + cost, "--overwrite"])
        for name, number in targets.items():
            invoke([*KUBE, "scale", "deployment/" + name, f"--replicas={counts[name]-number}"])
    return verify_stop(inventory, selected)


def restore(inventory, chosen, *, rollout_timeout=300):
    require_actions()
    selected = set(chosen)
    if not selected <= {s["id"] for s in inventory["slots"]}:
        raise ValueError("Restore target is outside this experiment")
    if inventory["system"] == "fineract":
        invoke([*compose_command(inventory["replicas"]), "start", *sorted(selected)])
    else:
        counts = Counter(s["service"] for s in inventory["slots"])
        targets = sorted({s["service"] for s in inventory["slots"] if s["id"] in selected})
        for name in targets:
            invoke([*KUBE, "scale", "deployment/" + name, f"--replicas={counts[name]}"])
        if rollout_timeout is not None:
            for name in targets:
                invoke([*KUBE, "rollout", "status", "deployment/" + name, f"--timeout={rollout_timeout}s"],
                       timeout=rollout_timeout+20)
