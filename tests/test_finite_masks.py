"""Check finite-mask registration and scoring with artificial deployments."""
from itertools import combinations
import math
import random
import unittest

from study import finite_masks as masks


def inventory(n):
    return {"slots": [{"id": f"s{i}"} for i in range(n)]}


def schedule(n, levels, repeats):
    by_condition = {k: {"masks": math.comb(n, k), "repeats": repeats} for k in levels}
    count = repeats*sum(item["masks"] for item in by_condition.values())
    allocations = dict.fromkeys(masks.ROLES, by_condition)
    seeds = {"direct": range(count), "validation": range(count, 2*count)}
    return masks.register(inventory(n), allocations, seeds, draw_seed=17, namespace="synthetic", first_day="2027-01-01")


def measurement(row, lo, hi=None):
    return {"seed": row["seed"], "deployment_id": f"test/{row['seed']}", "chosen": row["chosen"],
            "mask_id": row["mask_id"], "lo": lo, "hi": lo if hi is None else hi}


class FiniteMaskSmoke(unittest.TestCase):
    def test_fineract_all_masks_and_independent_cohorts(self):
        for n, expected in ((3, 7), (4, 15)):
            registered = schedule(n, range(1, n+1), 1)
            self.assertEqual(registered, schedule(n, range(1, n+1), 1))
            rows = [row for role in registered["roles"].values() for plan in role.values() for row in plan["rows"]]
            self.assertEqual(len(rows), 2*expected)
            self.assertEqual(len({row["seed"] for row in rows}), 2*expected)
            self.assertEqual(len({row["cohort"] for row in rows}), 2*expected)
            days = {row[label] for row in rows for label in ("date_healthy", "date_fault")}
            self.assertEqual(len(days), 4*expected)
            for role in masks.ROLES:
                for k in range(1, n+1):
                    sampled = registered["roles"][role][f"k{k}"]["rows"]
                    self.assertEqual({tuple(row["chosen"]) for row in sampled}, set(combinations(registered["slots"], k)))

    def test_large_frame_uses_budget_and_samples_unique_ranks(self):
        self.assertEqual(masks.budget_capacity(4, 2, runner_minutes=60, pair_upper_minutes=10, repeats=1),
                         {"population_masks": 6, "affordable_masks": 6, "census_affordable": True})
        result = masks.budget_capacity(100, 50, runner_minutes=61, pair_upper_minutes=10, repeats=2)
        self.assertEqual(result["affordable_masks"], 3)
        ranks = masks.sample_ranks(result["population_masks"], 3, random.Random(7))
        self.assertEqual(len(set(ranks)), 3)
        self.assertTrue(all(len(masks.unrank(list(range(100)), 50, rank)) == 50 for rank in ranks))
        unavailable = masks.budget_capacity(100, 50, runner_minutes=61, pair_upper_minutes=None, repeats=2)
        self.assertIsNone(unavailable["census_affordable"])

    def test_uneven_looks_weight_masks_equally_and_retain_unobserved_deployment(self):
        plan = schedule(3, [1], 2)["roles"]["validation"]["k1"]
        prefix = masks.registered_looks(plan, [2, 4, 6])[1]
        observations = [measurement(prefix["rows"][0], 60), measurement(prefix["rows"][1], 0),
                        measurement(prefix["rows"][2], 0), measurement(prefix["rows"][3], 60)]
        exact = masks.estimate(prefix, observations, outcome_bounds=(-100, 100), alpha=.05, family=3)
        self.assertEqual(exact["identification_on_sampled_masks"]["point"], 20)
        self.assertEqual(exact["mask_sampling_radius"], 0)
        self.assertGreater(exact["deployment_sampling_radius"], 0)
        incomplete = masks.estimate(prefix, observations[:3], outcome_bounds=(-100, 100), alpha=.05, family=3)
        self.assertAlmostEqual(incomplete["identification_on_sampled_masks"]["lo"], -20/3)
        self.assertAlmostEqual(incomplete["identification_on_sampled_masks"]["hi"], 80/3)
        with self.assertRaises(ValueError):
            masks.estimate(prefix, [*observations[:3], {**observations[3], "deployment_id": observations[0]["deployment_id"]}],
                           outcome_bounds=(-100, 100), alpha=.05, family=3)

    def test_sizing_waits_for_observed_within_mask_variation(self):
        plan = schedule(3, [1], 2)["roles"]["validation"]["k1"]
        observations = [measurement(row, row["seed"]-6) for row in plan["rows"]]
        observed = masks.estimate(plan, observations, outcome_bounds=(-100, 100), alpha=.05, family=1)
        inputs = {"decision_half_width": 4, "outcome_bounds": (-100, 100), "alpha": .05,
                  "family": 1, "runner_minutes": 120, "pair_upper_minutes": 10}
        planning = masks.pilot_repeats(observed, **inputs)
        self.assertEqual(planning["status"], "planning_estimate")
        self.assertEqual(planning["affordable_repeats_per_mask"], 4)
        self.assertGreater(planning["distribution_free_repeats_per_mask"], planning["pilot_variance_repeats_per_mask"])
        incomplete = masks.estimate(plan, observations[:3], outcome_bounds=(-100, 100), alpha=.05, family=1)
        self.assertIsNone(masks.pilot_repeats(incomplete, **inputs)["pilot_variance_repeats_per_mask"])
