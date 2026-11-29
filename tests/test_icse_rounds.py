"""Check that a new runner resumes precisely the unfinished registered round."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from study import icse_rounds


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
