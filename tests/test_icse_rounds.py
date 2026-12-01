"""Check that a new runner resumes precisely the unfinished registered round."""

from argparse import Namespace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from study import icse_rounds, round_recovery
from study.live import Load


class RepeatedRoundSmoke(unittest.TestCase):
    def test_checkpoint_keeps_measurement_when_restoration_fails(self):
        row = {"id": "fineract-r1-k1-s1", "system": "fineract", "profile": "hour", "replicas": 1,
               "slots": 3, "frame_sha256": "fixture", "condition": "k1", "seed": 1, "rounds": [], "errors": []}
        state = {"wave": 0, "source_sha": "test", "target": 250, "consecutive_stalled_waves": 0,
                 "series": {row["id"]: row}}
        worker = {"id": row["id"], "wave": 1, "source_sha": "test", "first_round": 1, "active_round": 1,
                  "phase": "restore", "rounds": [{"round": 1, "observed": {"overall": 0.0}}],
                  "error": {"type": "TimeoutExpired"}}
        with TemporaryDirectory() as temp:
            folder = Path(temp)/f"round-{row['id']}"
            folder.mkdir()
            (folder/"round-worker.json").write_text(json.dumps(worker), encoding="utf-8")
            self.assertEqual(icse_rounds.merge(state, Path(temp)), 1)
        self.assertEqual(row["rounds"][0]["observed"]["overall"], 0)
        self.assertEqual(row["errors"][0]["phase"], "restore")
        self.assertEqual(icse_rounds.planned_jobs(state)[0]["first_round"], 2)

    def test_persisted_sampling_frame_has_same_digest_as_runtime_tuples(self):
        self.assertEqual(icse_rounds.frame_digest([["api1", "fineract"]]),
                         icse_rounds.frame_digest([("api1", "fineract")]))

    def test_recovery_revision_resumes_from_the_prior_wave(self):
        row = dict(id="fineract-r3-k1-s1", system="fineract", profile="full", replicas=3, slots=5,
                   frame_sha256="fixture", condition="k1", seed=1, rounds=[{"round": 1}], errors=[])
        state = dict(system="fineract", mode="full", campaign="123", forecast_run="45", source_sha="old",
                     wave=2, target=250, series={row["id"]: row})
        with TemporaryDirectory() as temp:
            root = Path(temp)
            args = Namespace(system="fineract", mode="full", campaign="123", forecast_run="45",
                             previous=root/"previous.gz", output=root/"next.gz", recover_from="wrong")
            icse_rounds.write_state(args.previous, state)
            with patch.dict(os.environ, GITHUB_SHA="new", GITHUB_OUTPUT=str(root/"outputs")):
                with self.assertRaisesRegex(ValueError, "source revision"):
                    icse_rounds.prepare(args)
                args.recover_from = "old"
                icse_rounds.prepare(args)
            saved = icse_rounds.read_state(args.output)
            self.assertEqual(saved["recovery_revision"], {"previous_sha": "old", "previous_wave": 2})
            self.assertEqual(saved["series"], state["series"])
            self.assertEqual(icse_rounds.planned_jobs(saved)[0]["first_round"], 2)
            saved["wave"] = 3
            icse_rounds.write_state(args.previous, saved)
            args.recover_from = "new"
            with patch.dict(os.environ, GITHUB_SHA="tariff", GITHUB_OUTPUT=str(root/"outputs")):
                icse_rounds.prepare(args)
            resumed = icse_rounds.read_state(args.output)
            self.assertEqual(resumed["earlier_recovery_revisions"], [saved["recovery_revision"]])
            self.assertEqual(resumed["recovery_revision"], {"previous_sha": "new", "previous_wave": 3})
            self.assertEqual(resumed["series"], state["series"])

    def test_rail_tariff_restores_only_copies_of_the_observed_initial_row(self):
        tariff = ("c3e2c692-804b-43a0-b5d3-a2c40b609916", "1", "8", "2", "4")
        duplicate = ("15d21578-8bd4-4cf4-b802-548ebd4a48ff", *tariff[1:])
        evidence = []
        with patch.object(round_recovery, "read_rail_tariff", side_effect=([tariff, duplicate], [tariff])), \
                patch.object(round_recovery, "invoke") as invoke:
            round_recovery.restore_rail_tariff(tariff, evidence)
            statement = invoke.call_args.args[0][-1]
            self.assertIn(f"original.id = '{tariff[0]}'", statement)
            self.assertIn(f"copy_row.id IN ('{duplicate[0]}')", statement)
            self.assertEqual(evidence[0]["after"], [tariff])

        different = (*duplicate[:-1], "9")
        with patch.object(round_recovery, "read_rail_tariff", return_value=[tariff, different]), \
                patch.object(round_recovery, "invoke") as invoke:
            with self.assertRaisesRegex(ValueError, "differs from"):
                round_recovery.restore_rail_tariff(tariff, [])
            invoke.assert_not_called()

    def test_bank_restarts_only_the_missing_backend_after_a_timeout(self):
        with patch.object(round_recovery, "wait", side_effect=RuntimeError), \
                patch.object(round_recovery, "Registry") as registry, patch.object(round_recovery, "invoke") as invoke:
            registry.return_value.fineract_slots.return_value = {"first": "UP", "second": "DOWN", "third": "UP"}
            evidence = []
            round_recovery.recover_bank_apis(3, evidence)
            self.assertEqual(invoke.call_args.args[0][-4:], ["restart", "-t", "2", "api2"])
            self.assertEqual(evidence[0]["restarted"], ["api2"])

    def test_rail_replaces_only_stalled_running_pods(self):
        pending = {"order": {"pods": [
            {"pod": "healthy", "ready": True},
            {"pod": "delayed", "ready": False, "terminating": False, "phase": "Pending"},
            {"pod": "stalled", "ready": False, "terminating": False, "phase": "Running"},
        ]}}
        with patch.object(round_recovery, "rail_pending", side_effect=(pending, {})), \
                patch.object(round_recovery, "invoke") as invoke:
            evidence = []
            round_recovery.recover_rail_pods({"order": 3}, 1, evidence)
            self.assertEqual(invoke.call_args.args[0][-5:],
                             ["delete", "pod", "stalled", "--wait=false", "--ignore-not-found"])
            self.assertEqual(evidence[0]["replaced_pods"], ["stalled"])

    def test_each_repeated_payout_deposits_to_distinct_existing_accounts(self):
        load = Load.__new__(Load)
        load.system, load.seed, load.namespace = "fineract", 1, "smoke"
        load.fixtures = Mock(ticket_pool=[])
        load.fixtures.item.side_effect = lambda op, tag, when, user, **kw: {"op": op, "id": tag, **kw}
        first = load.prepare("round-1", 10, deposit_accounts=[101, 202])
        second = load.prepare("round-2", 10, deposit_accounts=[101, 202])
        self.assertEqual({row["deposit_account"] for row in first if row["op"] == "deposit"}, {101, 202})
        self.assertFalse({row["id"] for row in first} & {row["id"] for row in second})
        with self.assertRaises(ValueError):
            load.prepare("round-3", 10, deposit_accounts=[101, 101])
