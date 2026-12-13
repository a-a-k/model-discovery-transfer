"""Frozen fail-stop forecasts for the combined study's registered physical slots."""
from collections import Counter
from itertools import combinations
import math
from pathlib import Path
import random
import subprocess
import time

import yaml

from .campaign import read
from .live import EVIDENCE, OPERATIONS, require_actions, save
from .model import binary, inventory as runtime_inventory
from .telemetry import CONTRACTS, bering_spans, operation_for


FRACTIONS = (1, 3, 5, 7, 9)
TRIALS = 30_000
CONTROL_TRIALS = 4096
EXACT_SET_LIMIT = 50_000
TARGETS = {"fineract": ("fineract", "api2"), "train-ticket": ("ts-order-service", "ts-order-service#2")}
METHODS = ("pbs", "historical", "graph_exact", "zero", "route_replay")
TOOL_ERRORS = (OSError, ValueError, RuntimeError, KeyError, ImportError, subprocess.SubprocessError)


def slot_design(system, replicas, inventory, withdrawal_slot, *, random_only=False):
    if system not in TARGETS or replicas not in (1, 2, 3) or (inventory["system"], inventory["replicas"]) != (system, replicas):
        raise ValueError("Prediction inventory disagrees with the registered system or replica count")
    slots = {item["id"]: item["service"] for item in inventory["slots"]}
    target, default = TARGETS[system]
    if len(slots) != len(inventory["slots"]) or not all(slots) or not all(slots.values()) or Counter(slots.values())[target] != replicas:
        raise ValueError("Missing, duplicate or inconsistent physical slots")
    if system == "fineract":
        expected = {"gateway": "gateway", "db": "db"} | {f"api{i}": "fineract" for i in range(1, replicas+1)}
        if slots != expected:
            raise ValueError("Fineract physical slot inventory disagrees with the registered deployment")
    if replicas == 2 and not random_only:
        withdrawal_slot = withdrawal_slot or default
        if slots.get(withdrawal_slot) != target:
            raise ValueError("Named withdrawal slot is absent from the registered target tier")
    elif withdrawal_slot is not None:
        raise ValueError("Named withdrawal requires two initially healthy replicas")
    counts = {f"0.{level}": (level*len(slots)+9)//10 for level in FRACTIONS}
    conditions = {"healthy": {"k": 0}}
    for k in sorted(set(counts.values())):
        conditions[f"k{k}"] = {"k": k, "total_slots": len(slots), "achieved_fraction": k/len(slots),
                               "nominal_fractions": [p for p, count in counts.items() if count == k]}
    if withdrawal_slot:
        conditions["withdraw"] = {"k": 1, "slot": withdrawal_slot, "service": target}
    return dict(sorted(slots.items())), conditions


def operation_contract(system, op, *, complete_train_route=False):
    service, method, path, targets = CONTRACTS[op]
    if system == "fineract":
        return "gateway", method, path, (service, "db")
    if complete_train_route:
        # The released G1234 route obtains travel details, fares and residual
        # seats synchronously. Seat allocation calls the G-series order tier and
        # reads the DirectTicketAllocationProportion configuration.
        route = ("ts-travel-service", "ts-basic-service", "ts-station-service", "ts-train-service",
                 "ts-route-service", "ts-price-service", "ts-seat-service", "ts-order-service",
                 "ts-config-service")
        targets = (*targets, *route)
    # Both operations use the full deployment's shared relational store. A SQL audit alone cannot
    # create a new trace edge to it. Missing observed reachability censors the model forecast.
    return service, method, path, tuple(dict.fromkeys((*targets, "tsdb")))


def reached(entry, edges, dead=()):
    if entry in dead:
        return set()
    seen = {entry}
    stack = [entry]
    dead = set(dead)
    while stack:
        item = stack.pop()
        unseen = edges.get(item, set()) - seen - dead
        seen.update(unseen)
        stack.extend(unseen)
    return seen


def adjacency(edges):
    result = {}
    for edge in edges:
        if edge["kind"] == "sync" and edge["blocking"]:
            result.setdefault(edge["from"], set()).add(edge["to"])
    return result


def matches_mysql(span, endpoint):
    fields = span["attributes"]
    return (endpoint is not None and span["kind"] == "client"
            and fields.get("db.system.name", fields.get("db.system")) == "mysql"
            and fields.get("server.address") == endpoint["address"]
            and str(fields.get("server.port")) == str(endpoint["port"]))


def trace_evidence(groups, op, inventory_services, mysql_service=None):
    """Bind only matching server roots and retain witnessed per-trace blocking paths."""
    expected_service, method, _, _ = CONTRACTS[op]
    witnesses, trace_graphs, operation_groups = [], [], []
    for group in groups:
        if group["op"] != op:
            continue
        selected = {}
        children = {}
        for span in group["spans"]:
            children.setdefault(span["parent_span_id"], []).append(span)
        for root in group["spans"]:
            attrs = root["attributes"]
            if (root["service"] != expected_service or root["kind"] != "server"
                    or attrs.get("http.request.method", attrs.get("http.method", "")).upper() != method
                    or operation_for(attrs.get("http.route", attrs.get("url.path", root["name"])), method) != op):
                continue
            todo = [root]
            seen = set()
            sql = []
            edges = {}
            while todo:
                span = todo.pop()
                if span["span_id"] in seen:
                    continue
                seen.add(span["span_id"])
                selected[span["span_id"]] = span
                fields = span["attributes"]
                db_system = str(fields.get("db.system.name", fields.get("db.system", ""))).lower()
                if db_system in ("postgresql", "postgres") and span["service"] == "fineract":
                    sql.append(span["span_id"])
                if span["service"] in inventory_services and matches_mysql(span, mysql_service):
                    edges.setdefault(span["service"], set()).add(mysql_service["id"])
                for child in children.get(span["span_id"], []):
                    if (span["service"] != child["service"] and span["service"] in inventory_services
                            and child["service"] in inventory_services and not {span["kind"], child["kind"]} & {"producer", "consumer"}):
                        edges.setdefault(span["service"], set()).add(child["service"])
                    todo.append(child)
            witnesses.append({"source": group["source"], "trace": root["trace_id"], "root_span": root["span_id"],
                              "postgresql_spans": sorted(sql)})
            trace_graphs.append(edges)
        if selected:
            operation_groups.append({**group, "spans": list(selected.values())})
    return witnesses, trace_graphs, operation_groups


def rail_mysql_edges(operation_groups, mysql_service, services):
    """Resolve SQL client spans to the Service observed on this runner."""
    if mysql_service is None or mysql_service["id"] not in services:
        return [], []
    witnesses = {}
    for group in operation_groups:
        for span in group["spans"]:
            caller = span["service"]
            if caller not in services or not matches_mysql(span, mysql_service):
                continue
            witnesses.setdefault(caller, {"source": group["source"], "trace_id": span["trace_id"],
                                           "span_id": span["span_id"], "caller": caller, "peer": mysql_service})
    edges = [{"from": caller, "to": mysql_service["id"], "kind": "sync", "blocking": True,
              "attributes": {"evidence": "matched-mysql-client-span"}}
             for caller in sorted(witnesses)]
    return edges, [witnesses[caller] for caller in sorted(witnesses)]


def declared_fineract_edges():
    return [{"from": a, "to": b, "kind": "sync", "blocking": True,
             "attributes": {"evidence": "deployment-declared", "witness": witness}}
            for a, b, witness in (("gateway", "fineract", "deploy/fineract/haproxy.cfg; operation server span"),
                                  ("fineract", "db", "deploy/fineract/compose.yaml; operation PostgreSQL/JDBC span"))]


def control_values(evaluators, slots, conditions, seed):
    """Uniformly remove physical slots, retaining a service while any replica survives."""
    counts = Counter(slots.values())
    services = list(slots.values())
    values = {method: {} for method in evaluators}
    for ordinal, (condition, description) in enumerate(conditions.items()):
        if condition == "withdraw":
            masks = [(slots[description["slot"]],)]
            sample_count = 1
        else:
            k = description["k"]
            sample_count = math.comb(len(services), k)
            if sample_count <= EXACT_SET_LIMIT:
                masks = combinations(services, k)
            else:
                rng = random.Random(f"combined-control/{seed}/{ordinal}")
                masks = (rng.sample(services, k) for _ in range(CONTROL_TRIALS))
        exact = sample_count <= EXACT_SET_LIMIT
        trials = sample_count if exact else CONTROL_TRIALS
        totals = dict.fromkeys(evaluators, 0)
        cache = {}
        for victims in masks:
            dead = frozenset(service for service, count in Counter(victims).items() if counts[service] == count)
            if dead not in cache:
                cache[dead] = [evaluate(dead) for evaluate in evaluators.values()]
            for method, available in zip(evaluators, cache[dead]):
                totals[method] += available
        for method in evaluators:
            values[method][condition] = {"availability": totals[method]/trials, "trials": trials,
                                         "estimator": "exact_slot_enumeration" if exact else "seeded_slot_monte_carlo"}
    return values


def conditions_with_harm(records, conditions, reason):
    healthy = records.get("healthy", {}).get("availability")
    result = {}
    for name in conditions:
        record = records.get(name, {})
        value = record.get("availability")
        result[name] = {"availability": value, "harm_per_1000": 1000*(healthy-value) if healthy is not None and value is not None else None,
                        "status": "forecast" if value is not None else "abstain", **record}
        if value is None:
            result[name]["reason"] = reason
    return result


def preflight(folder, system, op, contract, docs, counts):
    entry, method, path, targets = contract
    static = folder/"inventory"
    static.mkdir()
    for name, doc in docs:
        if system in ("fineract","projected-compose"):
            doc = {"services": {service: {**conf, "deploy": {"replicas": counts[service]}}
                                for service, conf in doc["services"].items() if service in counts}}
        elif doc["metadata"]["name"] not in counts:
            continue
        (static/name).write_text(yaml.safe_dump(doc), encoding="utf-8")
    (static/"operation.tracetest.yaml").write_text(yaml.safe_dump({"type": "Test", "spec": {"id": op, "name": op,
        "trigger": {"type": "http", "httpRequest": {"url": "http://"+entry+path, "method": method}}}}), encoding="utf-8")
    save(folder/"goal.json", {"contract": {"name": "io.mb3r.procrustes.goal", "version": "0.1.0"},
        "scope": {"namespaces": ["compose" if system in ("fineract","projected-compose") else "transfer"], "services": sorted({entry, *targets})},
        "operation": {"id": op, "entry_service": entry, "method": method, "path": path,
                      "mandatory_targets": list(targets), "scenario_ref": "operation.tracetest.yaml"}})
    binary("procrustes", "analyze", "--source", "execution="+str(static.resolve()), "--goal", folder/"goal.json",
           "--out-dir", folder/"preflight", log=folder/"toolchain.log")


def forecast(folder, counts, timestamp, op, contract, signature, conditions, name, seed, *, trials=TRIALS):
    entry, _, _, targets = contract
    run_folder = folder/name
    run_folder.mkdir()
    overlay = {"name": "registered-slot-inventory", "services": [{"id": service, "replicas": count, "failure_eligible": True}
                                                                  for service, count in sorted(counts.items())]}
    save(run_folder/"overlay.json", overlay)
    binary("bering", "discover", "--input", folder/"topology.json", "--overlay", folder/"preflight/bering.overlay.yaml",
           "--overlay", run_folder/"overlay.json", "--discovered-at", timestamp, "--out", run_folder/"model.json",
           "--snapshot-out", run_folder/"snapshot.json", log=folder/"toolchain.log")
    fitted = read(run_folder/"model.json")
    fitted_counts = {service["id"]: service["replicas"] for service in fitted["services"]}
    eligible = {service["id"] for service in fitted["services"] if (service.get("metadata") or {}).get("failure_eligible", True)}
    if fitted_counts != counts or eligible != set(counts):
        raise ValueError("Stock Bering model has a different set of eligible physical slots")
    if not set(targets) <= reached(entry, adjacency(fitted["edges"])):
        raise ValueError("Bering snapshot lacks a required blocking path")
    predicate = {"type": "edge_aware", "entry_service": entry, "mandatory_targets": list(targets), "edge_modes": ["sync"]}
    save(run_folder/"predicate.json", {"schema_version": "1.1", "predicates": {op: predicate}})
    profiles = []
    for label, detail in conditions.items():
        if label.startswith("k"):
            profiles.append({"name": label, "sampling_mode": "fixed_k_replica_slots", "fixed_k_failures": detail["k"]})
        else:
            profiles.append({"name": label, "sampling_mode": "independent_replica", "trials": 1,
                             "reliability": {"services": dict.fromkeys(counts, 1.0), "edge_live_probability": 1}})
    save(run_folder/"analysis.json", {"schema_version": "1.3", "seed": seed, "trials": trials,
         "predicate_contract": str((run_folder/"predicate.json").resolve()), "profiles": profiles,
         "gate": {"mode": "report", "global_threshold": 0}})
    binary("sheaft", "run", "--model", run_folder/"model.json", "--analysis", run_folder/"analysis.json",
           "--out-dir", run_folder/"simulation", log=folder/"toolchain.log")
    results = {}
    for profile in read(run_folder/"simulation/report.json")["profiles"]:
        label, simulation = profile["name"], profile["simulation"]
        if label not in conditions or label in results or (label.startswith("k") and simulation.get("fixed_k_failures") != conditions[label]["k"]):
            raise ValueError("Sheaft returned unexpected fault conditions")
        availability = simulation["endpoint_availability"][signature]
        if type(availability) not in (int, float) or not 0 <= availability <= 1:
            raise ValueError("Invalid forecast availability")
        results[label] = {"availability": availability, "estimator": simulation["sampling_mode"], "trials": simulation["trials"]}
    if set(results) != set(conditions):
        raise ValueError("Incomplete stock Sheaft forecast")
    return fitted, results


def fit_operation(folder, system, op, groups, slots, conditions, seed, docs, supplemental, *,
                  mysql_service=None, pbs_only=False):
    counts = dict(Counter(slots.values()))
    contract = operation_contract(system, op, complete_train_route=pbs_only)
    entry, method, path, mandatory = contract
    required = set(mandatory)
    signature = f"{entry}:{method} {path}"
    started = time.monotonic()
    roots, trace_graphs, rooted_groups = trace_evidence(groups, op, counts, mysql_service)
    stats = {"acquired_groups": dict(Counter(group["source"] for group in groups if group["op"] == op)),
             "matched_roots": len(roots), "operation_witnesses": str(folder/"witnesses.json"),
             "external_entry": entry, "mandatory_targets": list(mandatory)}
    save(folder/"witnesses.json", roots)
    graphs = []
    if system == "fineract" and any(root["postgresql_spans"] for root in roots):
        graphs = [adjacency(declared_fineract_edges())]
    if system == "train-ticket":
        graphs = [graph for graph in trace_graphs if required <= reached(entry, graph)]

    records = {}
    if graphs and not pbs_only:
        unique = {}
        for graph in graphs:
            key = tuple((source, tuple(sorted(targets))) for source, targets in sorted(graph.items()))
            unique[key] = (graph, unique.get(key, (graph, 0))[1]+1)

        def replay(dead):
            return sum(weight for graph, weight in unique.values() if required <= reached(entry, graph, dead))/len(graphs)

        records.update(control_values({"route_replay": replay}, slots, conditions, seed))
    stats["trace_replay"] = {"complete_routes": len(graphs), "seconds": time.monotonic()-started,
                             "source": "deployment-declared" if system == "fineract" else "raw_observed_call_paths"}
    if not roots or (system == "fineract" and not graphs):
        stats.update(status="coverage_gap", reason="missing_matching_operation_entry" if not roots else "missing_descendant_postgresql_witness")
        return records, stats

    stage_start = time.monotonic()
    stage = "bering_trace_discovery"
    try:
        operation_groups = rooted_groups
        if system == "train-ticket" and supplemental:
            # The joint trace view can introduce observed services absent from the native view.
            rooted_ids = {(root["source"], root["trace"]) for root in roots}
            operation_groups = [group for group in groups if group["op"] == op and any(
                (group["source"], span["trace_id"]) in rooted_ids for span in group["spans"])]
        spans = bering_spans(operation_groups, op)
        timestamp = min(span["start_time"] for span in spans)
        save(folder/"observations.json", {"spans": spans})
        binary("bering", "discover", "--input", folder/"observations.json", "--out", folder/"observed.json",
               "--snapshot-out", folder/"observed-snapshot.json", "--discovered-at", timestamp, log=folder/"toolchain.log")
        observed = read(folder/"observed.json")
        stats["bering_trace_discovery_seconds"] = time.monotonic()-stage_start
        edges = observed["edges"]
        stats["non_inventory_observed_services"] = sorted({service["id"] for service in observed["services"]}-set(counts))
        scoped = []
        for edge in edges:
            if edge["from"] in counts and edge["to"] in counts:
                scoped.append({key: edge[key] for key in ("from", "to", "kind", "blocking", "identity") if key in edge}
                              | {"attributes": {"evidence": "bering-observed", "observed_edge_id": edge["id"]}})
        if system == "fineract":
            declared = declared_fineract_edges()
            pairs = {(edge["from"], edge["to"]) for edge in declared}
            scoped = [edge for edge in scoped if (edge["from"], edge["to"]) not in pairs]+declared
        if system == "train-ticket":
            observed_services = ({service["id"] for service in observed["services"]} | {"tsdb"}) & set(counts)
            sql_edges, proof = rail_mysql_edges(operation_groups, mysql_service, observed_services)
            scoped.extend(sql_edges)
            stats["http_graph_source"] = "joint_trace_view" if supplemental else "native_rooted_traces"
            stats["mysql_client_witnesses"] = proof
        graph = adjacency(scoped)
        reachable = reached(entry, graph)
        stats["reachable_services"] = sorted(reachable)
        stats["unconnected_eligible_services"] = sorted(set(counts)-reachable)
        stats["missing_paths"] = sorted(required-reachable)
        if stats["missing_paths"]:
            stats.update(status="coverage_gap", reason="required_path_missing", seconds=time.monotonic()-stage_start)
            return records, stats

        if not pbs_only:
            controls_start = time.monotonic()
            # Both the archived rule and exact evaluation check all predeclared targets.
            controls = control_values({"graph_exact": lambda dead: required <= reached(entry, graph, dead)}, slots, conditions, seed)
            records.update(controls)
            records["historical"] = {name: {**record, "same_estimand_as": "graph_exact"}
                                     for name, record in controls["graph_exact"].items()}
            stats["controls"] = {"graph_exact_seconds": time.monotonic()-controls_start,
                "historical_implementation": "a-a-k/socialnet-resilience@a4621f55937571173bb5bea098a527cf836913f1/resilience.py",
                "fixed_required_targets": list(mandatory), "reachable_leaves": sorted(s for s in reachable if not graph.get(s))}

        stage = "procrustes_preflight"
        preflight_started = time.monotonic()
        preflight(folder, system, op, contract, docs(), counts)
        stats["procrustes_preflight_seconds"] = time.monotonic()-preflight_started
        stage = "bering_and_sheaft_fixed_slot_profiles"
        fixed_started = time.monotonic()
        endpoints = [{"id": signature, "entry_service": entry, "method": method, "path": path, "predicate_ref": op,
                      "semantics": {"predicate_mode": "external_predicate", "mandatory_targets": list(mandatory),
                                    "dependency_modes": ["sync"], "source": "registered-operation"}}]
        observed_services = {service["id"] for service in observed["services"]}
        topology = {"source": {"type": "topology_api", "ref": "combined://registered-inventory-and-operation-evidence"},
                    "services": [{"id": service, "name": service, "replicas": count, "failure_eligible": True,
                                  "labels": {"scope": "registered-data-plane-slot", "observed": str(service in observed_services).lower()}}
                                 for service, count in sorted(counts.items())],
                    "edges": scoped, "endpoints": endpoints}
        save(folder/"topology.json", topology)
        options = {"trials": 900_000} if pbs_only else {}
        fitted, values = forecast(folder, counts, timestamp, op, contract, signature,
            {label: detail for label, detail in conditions.items() if label != "withdraw"}, "random", seed, **options)
        stats["fixed_slot_forecast_seconds"] = time.monotonic()-fixed_started
        fitted_graph = adjacency(fitted["edges"])
        if fitted_graph != graph:
            raise ValueError("Bering handoff changed the blocking graph evaluated by the controls")
        records["pbs"] = values
        if "withdraw" in conditions:
            stage = "bering_and_sheaft_named_withdrawal"
            withdrawal_started = time.monotonic()
            target = conditions["withdraw"]["service"]
            reduced, withdrawn = forecast(folder, {**counts, target: counts[target]-1}, timestamp, op, contract, signature,
                {"withdraw": conditions["withdraw"]}, "withdrawal", seed)
            stats["withdrawal_forecast_seconds"] = time.monotonic()-withdrawal_started
            if adjacency(reduced["edges"]) != graph:
                raise ValueError("Named withdrawal changed the blocking graph beyond the registered slot")
            values.update(withdrawn)
        stats.update(status="forecast", reason="blocking_graph_with_registered_slots")
    except TOOL_ERRORS as error:
        stats.update(status="tool_error", reason=stage, error_type=type(error).__name__, error=str(error)[:450])
    stats["seconds"] = time.monotonic()-stage_start
    return records, stats


def acquire(system, seed, replicas, inventory, windows, supplemental, *, withdrawal_slot=None, batch=None,
            pbs_only=False):
    """Accept normalized native groups and lazily acquire separate normalized OBI groups for gaps."""
    require_actions()
    slots, conditions = slot_design(system, replicas, inventory, withdrawal_slot, random_only=pbs_only)
    native = list(windows)
    if any(group["source"] != "native" for group in native):
        raise ValueError("Native and supplemental observation groups must be supplied separately")
    folder = EVIDENCE/"combined-model"
    folder.mkdir(parents=True, exist_ok=False)
    save(folder/"registered-inventory.json", inventory)
    docs_cache = None

    def docs():
        nonlocal docs_cache
        if docs_cache is None:
            docs_cache = runtime_inventory(system)
        return docs_cache

    def fit(source, op, groups):
        output = folder/source/op
        output.mkdir(parents=True)
        options = {"mysql_service": inventory.get("mysql_service")} if system == "train-ticket" else {}
        if pbs_only:
            options["pbs_only"] = True
        result, diagnostics = fit_operation(output, system, op, groups, slots, conditions, seed, docs,
                                            source == "supplement", **options)
        save(output/"diagnostics.json", diagnostics)
        save(output/"forecasts.json", result)
        return result, diagnostics

    results = {op: fit("native", op, native) for op in OPERATIONS[system]}
    chosen = dict(results)
    gaps = [op for op, (_, diagnostic) in results.items() if diagnostic["status"] == "coverage_gap"]
    supplement_info = {"triggered_for": gaps, "requested": bool(gaps and supplemental is not None), "seconds": 0}
    if supplement_info["requested"]:
        started = time.monotonic()
        try:
            extra = list(supplemental() if callable(supplemental) else supplemental)
            if any(group["source"] != "obi" for group in extra):
                raise ValueError("Supplemental groups must originate from the OBI acquisition")
            supplement_info.update(groups=len(extra), status="collected" if extra else "no_observed_groups")
        except TOOL_ERRORS as error:
            extra = []
            supplement_info.update(status="acquisition_failure", error_type=type(error).__name__, error=str(error)[:450])
        supplement_info["seconds"] = time.monotonic()-started
        if extra:
            for op in gaps:
                chosen[op] = fit("supplement", op, native+extra)
    operations, selection = {}, {}
    zero = {label: {"availability": 1.0, "estimator": "no_change"} for label in conditions}
    for op, (records, diagnostic) in chosen.items():
        native_records = results[op][0]
        operations[op] = {}
        for method in ("pbs",) if pbs_only else METHODS:
            values = zero if method == "zero" else records.get(method, native_records.get(method, {}))
            reason = "no_complete_witnessed_call_path" if method == "route_replay" else diagnostic["reason"]
            operations[op][method] = conditions_with_harm(values, conditions, reason)
        selection[op] = {"native": results[op][1], "selected": diagnostic,
                         "selected_source": "native" if chosen[op] is results[op] else "supplement"}
    return {"schema_version": 1, "system": system, "seed": seed, "replicas": replicas, "batch": batch,
            "inventory": inventory, "total_slots": len(slots), "conditions": conditions, "operations": operations,
            "forecast_semantics": "structural_fail_stop_reachability; no deadline, queueing or business effect calibration",
            "diagnostics": {"provenance": selection, "supplement": supplement_info}}
