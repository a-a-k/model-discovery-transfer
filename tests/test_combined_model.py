"""Synthetic checks of the exact failure frame, route evidence and abstentions."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from study import combined_model as model


def fineract_inventory(replicas=2):
    slots = {"api1": "fineract", "gateway": "gateway", "db": "db"}
    if replicas == 2:
        slots["api2"] = "fineract"
    return {"system": "fineract", "replicas": replicas,
            "slots": [{"id": name, "service": service} for name, service in slots.items()]}


def fineract_group(op, source="native", sql=True):
    service, method, route, _ = model.CONTRACTS[op]
    tid = "12345678901234567890123456789012"
    common = {"trace_id": tid, "service": service, "start_time": "2025-01-01T00:00:00Z",
              "end_time": "2025-01-01T00:00:01Z"}
    root = {**common, "span_id": "1234567890123456", "parent_span_id": "", "name": method+" "+route,
            "kind": "server", "attributes": {"http.route": route, "http.request.method": method}}
    witness = {**common, "span_id": "2234567890123456", "parent_span_id": root["span_id"],
               "name": "database operation", "kind": "client", "attributes": {"db.system": "postgresql"}}
    return {"op": op, "source": source, "spans": [root, witness] if sql else [root]}


class CombinedModelSmoke(unittest.TestCase):
    def test_random_counts_and_named_withdrawal_have_distinct_estimands(self):
        slots, conditions = model.slot_design("fineract", 2, fineract_inventory(), None)
        self.assertEqual(set(conditions), {"healthy", "k1", "k2", "k3", "k4", "withdraw"})
        self.assertEqual(conditions["k2"]["nominal_fractions"], ["0.3", "0.5"])
        graph = model.adjacency(model.declared_fineract_edges())
        controls = {"graph_exact": lambda dead: {"db", "fineract"} <= model.reached("gateway", graph, dead)}
        result = model.control_values(controls, slots, conditions, 16)["graph_exact"]
        self.assertEqual([result[c]["availability"] for c in ("healthy", "k1", "k2", "withdraw")], [1, .5, 0, 1])
        contrast = model.conditions_with_harm(result, conditions, "test")
        self.assertEqual(contrast["k1"]["harm_per_1000"], 500)
        solo_slots, solo_conditions = model.slot_design("fineract", 1, fineract_inventory(1), None)
        self.assertNotIn("withdraw", solo_conditions)
        self.assertEqual(model.control_values(controls, solo_slots, solo_conditions, 16)["graph_exact"]["k1"]["availability"], 0)

    def test_only_missing_operation_triggers_separately_identified_obi(self):
        def fake_fit(folder, system, op, groups, slots, conditions, seed, docs, supplemental):
            roots, _, _ = model.trace_evidence(groups, op, set(slots.values()))
            if any(root["postgresql_spans"] for root in roots):
                return {"pbs": {"healthy": {"availability": 1}}}, {"status": "forecast", "reason": "verified"}
            return {}, {"status": "coverage_gap", "reason": "missing_postgresql"}

        native = [fineract_group("read-account"), fineract_group("deposit", sql=False)]
        obi = [fineract_group("deposit", source="obi")]
        with TemporaryDirectory() as tmp, patch.object(model, "EVIDENCE", Path(tmp)), \
                patch.object(model, "require_actions"), patch.object(model, "fit_operation", side_effect=fake_fit) as fit:
            result = model.acquire("fineract", 16, 2, fineract_inventory(), native, lambda: obi)
        self.assertEqual(result["diagnostics"]["supplement"]["triggered_for"], ["deposit"])
        self.assertEqual([call.args[2] for call in fit.call_args_list], ["read-account", "deposit", "deposit"])
        self.assertEqual(result["diagnostics"]["provenance"]["read-account"]["selected_source"], "native")
        self.assertEqual(result["diagnostics"]["provenance"]["deposit"]["selected_source"], "supplement")

    def test_out_of_operation_sql_cannot_create_a_path(self):
        group = fineract_group("deposit")
        group["spans"][1]["parent_span_id"] = "orphan"
        roots, _, _ = model.trace_evidence([group], "deposit", {"fineract", "db", "gateway"})
        self.assertEqual(roots[0]["postgresql_spans"], [])

    def test_unwitnessed_train_ticket_route_preserves_every_condition(self):
        inventory = {"system": "train-ticket", "replicas": 2, "slots": [
            {"id": service+"#"+str(index), "service": service} for service, index in (
                ("ts-order-service", 1), ("ts-order-service", 2), ("ts-gateway-service", 1), ("tsdb", 1))]}
        with TemporaryDirectory() as tmp, patch.object(model, "EVIDENCE", Path(tmp)), patch.object(model, "require_actions"), \
                patch.object(model, "binary") as binary:
            results = model.acquire("train-ticket", 16, 2, inventory, [], lambda: [])
            binary.assert_not_called()
        for op in ("reserve", "search"):
            methods = results["operations"][op]
            self.assertEqual(set(methods), set(model.METHODS))
            self.assertEqual(set(methods["pbs"]), set(results["conditions"]))
            self.assertEqual(methods["pbs"]["withdraw"]["status"], "abstain")
            self.assertEqual(methods["zero"]["withdraw"]["harm_per_1000"], 0)
