"""Restore the healthy deployment between measured outage windows."""

from collections import Counter
import re
import socket
import subprocess
import time
from uuid import UUID

from .combined_campaign import restore_connection
from .combined_faults import KUBE, compose_command, invoke, kube_state, restore
from .readiness import Registry, wait


INFRASTRUCTURE = {"db", "tsdb", "nacos", "rabbitmq"}
BANK_BACKENDS = ("first", "second", "third")
TARIFF_SERVICE = "ts-consign-price-service"
TARIFF_COLUMNS = ("initial_weight", "initial_price", "within_price", "beyond_price")


def read_rail_tariff():
    columns = ", ".join(("id", *TARIFF_COLUMNS))
    raw = invoke(["bash", "scripts/train-ticket.sh", "sql",
                  f"SELECT {columns} FROM consign_price WHERE idx = 0 ORDER BY id"], timeout=25)
    return [tuple(line.split("\t")) for line in raw.splitlines()]


def rail_tariff_baseline():
    rows = read_rail_tariff()
    if len(rows) != 1:
        raise ValueError(f"Expected one initial Train Ticket tariff, found {len(rows)}")
    return rows[0]


def restore_rail_tariff(baseline, evidence):
    rows = read_rail_tariff()
    if rows == [baseline]:
        return
    event = {"tariff_idx": 0, "expected": baseline, "observed": rows}
    evidence.append(event)
    if baseline not in rows or any(row[1:] != baseline[1:] for row in rows):
        raise ValueError("Train Ticket tariff differs from its witnessed initial value")
    retained = str(UUID(baseline[0]))
    extras = ", ".join(f"'{UUID(row[0])}'" for row in rows if row != baseline)
    match = " AND ".join(f"copy_row.{column} <=> original.{column}" for column in TARIFF_COLUMNS)
    # Both the selected copies and the retained row must still match when this
    # statement runs. Save the witnessed rows and verify the result afterwards.
    invoke(["bash", "scripts/train-ticket.sh", "sql",
            "DELETE copy_row FROM consign_price AS copy_row JOIN consign_price AS original "
            f"ON original.id = '{retained}' AND original.idx = 0 AND {match} "
            f"WHERE copy_row.idx = 0 AND copy_row.id IN ({extras})"], timeout=25)
    event["after"] = read_rail_tariff()
    if event["after"] != [baseline]:
        raise RuntimeError("Train Ticket tariff recovery failed to restore the single initial row")


def await_infrastructure(system, services):
    if not services:
        return
    addresses = {name: invoke([*KUBE, "get", "service", name, "-o", "jsonpath={.spec.clusterIP}"])
                 for name in sorted(services & {"nacos", "rabbitmq"})}
    until = time.monotonic() + 180
    while True:
        try:
            if system == "fineract":
                invoke(["bash", "scripts/fineract.sh", "sql", "SELECT 1"], timeout=25)
            if "tsdb" in services:
                invoke([*KUBE, "exec", "deploy/tsdb", "--", "mysql", "--protocol=TCP", "-h127.0.0.1",
                        "-uts", "-pstudy-only", "ts", "-NBe", "SELECT 1"], timeout=25)
            if "nacos" in addresses:
                invoke(["curl", "--noproxy", "*", "-fsS", "--max-time", "4",
                        f"http://{addresses['nacos']}:8848/nacos/v1/console/health/readiness"], timeout=6)
            if "rabbitmq" in addresses:
                with socket.create_connection((addresses["rabbitmq"], 5672), timeout=4):
                    pass
            return
        except (OSError, subprocess.SubprocessError) as error:
            if time.monotonic() >= until:
                raise RuntimeError(f"Infrastructure did not recover: {sorted(services)}") from error
            time.sleep(3)


def recover_bank_apis(replicas, evidence):
    try:
        wait("fineract", replicas, timeout=60)
    except RuntimeError:
        slots = Registry("fineract").fineract_slots()
        unhealthy = [f"api{index}" for index, name in enumerate(BANK_BACKENDS[:replicas], 1)
                     if slots[name].split()[0] != "UP"]
        if unhealthy:
            evidence.append({"restarted": unhealthy, "haproxy": slots})
            invoke([*compose_command(replicas), "restart", "-t", "2", *unhealthy])


def rail_pending(expected, timeout):
    until = time.monotonic() + timeout
    while True:
        counts, pods = kube_state(diagnostics=True)
        pending = {name: {"expected": count, "desired": counts.get(name), "pods": pods[name]}
                   for name, count in expected.items() if counts.get(name) != count or len(pods[name]) != count
                   or any(not pod["ready"] or pod["terminating"] for pod in pods[name])}
        if not pending or time.monotonic() >= until:
            return pending
        time.sleep(3)


def recover_rail_pods(expected, starting, evidence):
    # The pinned manifests defer their readiness probes for 60 seconds. Allow
    # more time when restoring many JVMs on one runner, then retry stalled pods.
    timeout = 180 + 12 * starting
    pending = rail_pending(expected, timeout)
    if pending:
        unready = [pod["pod"] for service in pending.values() for pod in service["pods"]
                   if not pod["ready"] and not pod["terminating"] and pod.get("phase") == "Running"
                   and not any(c["waiting"] not in (None, "CrashLoopBackOff") for c in pod.get("containers", []))]
        evidence.append({"replaced_pods": unready, "before_retry": pending})
        if unready:
            invoke([*KUBE, "delete", "pod", *unready, "--wait=false", "--ignore-not-found"])
        pending = rail_pending(expected, timeout)
        if pending:
            event = {"after_retry": pending}
            evidence.append(event)
            if TARIFF_SERVICE in pending:
                pod = next((p for p in pending[TARIFF_SERVICE]["pods"] if not p["terminating"]), None)
                if pod:
                    try:
                        logs = invoke([*KUBE, "logs", pod["pod"], "--previous", "--tail=180"], timeout=15)
                        event["tariff_startup_causes"] = sorted(set(re.findall(
                            r"Caused by: ([\w.$]+(?:Exception|Error))\b", logs)))
                    except (OSError, subprocess.SubprocessError) as error:
                        event["tariff_startup_log_error"] = type(error).__name__
            raise RuntimeError(f"Train Ticket pods did not recover: {', '.join(sorted(pending))}")


def restore_round(system, replicas, inventory, chosen, evidence, *, rail_tariff=None):
    service_by_slot = {slot["id"]: slot["service"] for slot in inventory["slots"]}
    infrastructure = [slot for slot in chosen if service_by_slot[slot] in INFRASTRUCTURE]
    services = {service_by_slot[slot] for slot in infrastructure}
    expected = Counter(service_by_slot.values())
    if infrastructure:
        restore(inventory, infrastructure, rollout_timeout=None)
        if system == "train-ticket":
            recover_rail_pods({name: expected[name] for name in services}, len(infrastructure), evidence)
        await_infrastructure(system, services)
    if rail_tariff is not None:
        restore_rail_tariff(rail_tariff, evidence)

    remaining = sorted(set(chosen) - set(infrastructure))
    if remaining:
        restore(inventory, remaining, rollout_timeout=None)
    if system == "fineract":
        recover_bank_apis(replicas, evidence)
    else:
        recover_rail_pods(expected, len(remaining), evidence)
        if rail_tariff is not None:
            restore_rail_tariff(rail_tariff, evidence)
    restore_connection(system, replicas)
