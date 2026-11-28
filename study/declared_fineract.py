"""Configuration-only prediction on the specific shared-bank-backend deployment."""
import argparse
import hashlib
import math
import os
from pathlib import Path
import time

from .live import require_actions, save


COMPOSE = Path("deploy/fineract/compose.yaml")
ROUTING = Path("deploy/fineract/haproxy.cfg")
# Both inputs are small, pinned and shared with all alternatives. The inspected configuration
# has one HAProxy frontend/default round-robin backend, equivalent API roles and one PostgreSQL.
SUPPORTED = {"composition": "c9355d702fc4f1587b5a569ad648eaad2117ad4a",
             "routing": "86a5a00f7197e36b2798702c6b98e03c00e49b81"}
POLICY = "declared_fineract_then_hybrid"


def git_blob(path):
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    payload = f"blob {len(data)}\0".encode() + data
    return hashlib.sha1(payload).hexdigest()


def forecast(system, replicas, condition, *, composition, routing, inventory=None):
    if (system != "fineract" or replicas not in (1, 2) or not Path(composition).is_file()
            or not Path(routing).is_file()):
        return None
    blobs = {"composition": git_blob(composition), "routing": git_blob(routing)}
    if blobs != SUPPORTED:
        return None
    if inventory is not None:
        slots = {("api1", "fineract"), ("gateway", "gateway"), ("db", "db")}
        if replicas == 2:
            slots.add(("api2", "fineract"))
        observed = inventory.get("slots", [])
        if ((inventory.get("system"), inventory.get("replicas")) != (system, replicas)
                or len(observed) != len(slots) or {(s["id"], s["service"]) for s in observed} != slots):
            return None
    if condition == "healthy" or condition == "withdraw" and replicas == 2:
        available = 1
    elif condition.startswith("k") and condition[1:].isdigit():
        k = int(condition[1:])
        if not 1 <= k <= replicas + 2:
            return None
        available = math.comb(replicas, k) / math.comb(replicas + 2, k) if k < replicas else 0
    else:
        return None
    return {"availability": available, "harm_per_1000": 1000 * (1 - available), "status": "forecast",
            "policy": POLICY, "evidence": blobs}


def register(out, source_sha, source_run, source_attempt):
    require_actions()
    doc = {"schema_version": 1, "policy": POLICY, "source_sha": source_sha, "registered_at": time.time(),
           "registration_commit": os.environ["GITHUB_SHA"], "registration_run": os.environ["GITHUB_RUN_ID"],
           "source_run": str(source_run), "source_attempt": int(source_attempt),
           "policy_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
           "configuration_sha256": {k: hashlib.sha256(p.read_bytes()).hexdigest()
                                    for k, p in (("composition", COMPOSE), ("routing", ROUTING))},
           "operations": ["deposit", "read-account"], "fallback": "hybrid",
           "assumptions": "Shared API role and mandatory live gateway and database for the declared account read and deposit; structural fail-stop prediction. Queueing and successful recovery are evaluated on independent observations.",
           "predictions": {}}
    for replicas in (1, 2):
        labels = ["healthy", *(f"k{k}" for k in range(1, replicas + 3))]
        if replicas == 2:
            labels.append("withdraw")
        doc["predictions"][str(replicas)] = {
            label: forecast("fineract", replicas, label, composition=COMPOSE, routing=ROUTING) for label in labels}
    if any(v is None for group in doc["predictions"].values() for v in group.values()):
        raise ValueError("Configuration outside the registered structural contracts")
    path = out / "declared-registration.json"
    save(path, doc)
    (out / "declared-registration.sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest()
                                                      + "  declared-registration.json\n", encoding="ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--source-run", default=os.getenv("GITHUB_RUN_ID"))
    parser.add_argument("--source-attempt", default=os.getenv("GITHUB_RUN_ATTEMPT", "1"))
    args = parser.parse_args()
    register(args.out, args.source_sha, args.source_run, args.source_attempt)
