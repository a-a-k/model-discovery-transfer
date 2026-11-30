"""Restore the healthy deployment between measured outage windows."""

from collections import Counter
import socket
import subprocess
import time

from .combined_campaign import restore_connection
from .combined_faults import KUBE, compose_command, invoke, kube_state, restore
from .readiness import Registry, wait


INFRASTRUCTURE = {"db", "tsdb", "nacos", "rabbitmq"}
BANK_BACKENDS = ("first", "second", "third")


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
            evidence.append({"after_retry": pending})
            raise RuntimeError(f"Train Ticket pods did not recover: {', '.join(sorted(pending))}")


def restore_round(system, replicas, inventory, chosen, evidence):
    service_by_slot = {slot["id"]: slot["service"] for slot in inventory["slots"]}
    infrastructure = [slot for slot in chosen if service_by_slot[slot] in INFRASTRUCTURE]
    services = {service_by_slot[slot] for slot in infrastructure}
    expected = Counter(service_by_slot.values())
    if infrastructure:
        restore(inventory, infrastructure, rollout_timeout=None)
        if system == "train-ticket":
            recover_rail_pods({name: expected[name] for name in services}, len(infrastructure), evidence)
        await_infrastructure(system, services)

    remaining = sorted(set(chosen) - set(infrastructure))
    if remaining:
        restore(inventory, remaining, rollout_timeout=None)
    if system == "fineract":
        recover_bank_apis(replicas, evidence)
    else:
        recover_rail_pods(expected, len(remaining), evidence)
    restore_connection(system, replicas)
