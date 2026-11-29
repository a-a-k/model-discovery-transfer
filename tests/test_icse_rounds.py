"""Check that a new runner resumes precisely the unfinished registered round."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from study import icse_rounds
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
