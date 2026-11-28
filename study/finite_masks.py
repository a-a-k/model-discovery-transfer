"""Register independent campaigns for uniformly sampled finite outage masks."""
from collections import defaultdict
from datetime import date, timedelta
import math
import random
from statistics import NormalDist, mean, variance


ROLES = ("direct", "validation")


def budget_capacity(n, k, *, runner_minutes, pair_upper_minutes, repeats):
    if type(n) is not int or type(k) is not int or not 1 <= k <= n or type(repeats) is not int or repeats < 1:
        raise ValueError("Invalid slot count, fault size or repetition count")
    universe = math.comb(n, k)
    if not math.isfinite(runner_minutes) or runner_minutes < 0:
        raise ValueError("Register a nonnegative runner-minute budget")
    if pair_upper_minutes is None:
        return {"population_masks": universe, "affordable_masks": None, "census_affordable": None}
    if not math.isfinite(pair_upper_minutes) or pair_upper_minutes <= 0:
        raise ValueError("An upper cost bound must be positive")
    affordable = min(universe, math.floor(runner_minutes/(pair_upper_minutes*repeats)))
    return {"population_masks": universe, "affordable_masks": affordable, "census_affordable": affordable == universe}


def sample_ranks(population, count, rng):
    # Floyd sampling works even when C(n,k) exceeds the platform's range length.
    ranks = set()
    for upper in range(population-count, population):
        candidate = rng.randrange(upper+1)
        ranks.add(upper if candidate in ranks else candidate)
    order = sorted(ranks)
    rng.shuffle(order)
    return order


def unrank(slots, k, rank):
    """Return the rank-th lexicographic subset without constructing the other subsets."""
    chosen = []
    for index, slot in enumerate(slots):
        width = math.comb(len(slots)-index-1, k-1)
        if rank >= width:
            rank -= width
        else:
            chosen.append(slot)
            k -= 1
            if not k:
                return chosen
    raise ValueError("Mask rank outside population")


def register(inventory, allocations, campaign_seeds, *, draw_seed, namespace, first_day=None):
    """Allocate fresh paired campaigns. Budgets and counts come from the caller's protocol."""
    slots = sorted(item["id"] for item in inventory["slots"])
    if not slots or len(set(slots)) != len(slots) or not all(slots) or not namespace:
        raise ValueError("A stable, nonempty physical slot frame and cohort namespace are required")
    if set(allocations) != set(ROLES) or set(campaign_seeds) != set(ROLES):
        raise ValueError("Declare separate direct and validation allocations")
    seeds = {role: list(campaign_seeds[role]) for role in ROLES}
    combined = seeds["direct"]+seeds["validation"]
    if any(type(seed) is not int for seed in combined) or len(set(combined)) != len(combined):
        raise ValueError("Campaign seeds must be distinct across both roles")
    start = date.fromisoformat(first_day) if first_day is not None else None
    serial = 0
    plans = {}
    for role in ROLES:
        campaigns = 0
        plans[role] = {}
        for k, allocation in sorted(allocations[role].items()):
            if type(k) is not int or not 1 <= k <= len(slots):
                raise ValueError("Requested condition is outside the physical frame")
            size = math.comb(len(slots), k)
            masks, repeats = allocation["masks"], allocation["repeats"]
            if type(masks) is not int or type(repeats) is not int or not 1 <= masks <= size or repeats < 1:
                raise ValueError("Invalid mask count or independent repetitions")
            if campaigns+masks*repeats > len(seeds[role]):
                raise ValueError(f"Insufficient reserved {role} campaign seeds")
            rng = random.Random(f"finite-masks/v1/{namespace}/{draw_seed}/{role}/{k}")
            ranks = sample_ranks(size, masks, rng)
            rows = []
            for replicate in range(1, repeats+1):
                for position, rank in enumerate(ranks, start=1):
                    seed = seeds[role][campaigns]
                    chosen = unrank(slots, k, rank)
                    row = {"condition": f"k{k}", "mask_id": f"k{k}-{rank}", "chosen": chosen,
                           "seed": seed, "replicate": replicate, "mask_order": position, "role": role,
                           "arm_order": ["fault", "healthy"] if seed % 2 == 0 else ["healthy", "fault"],
                           "cohort": f"{namespace}/{role}/{seed}",
                           "cohort_healthy": f"{namespace}/{role}/{seed}/healthy",
                           "cohort_fault": f"{namespace}/{role}/{seed}/fault"}
                    if start is not None:
                        row.update(date_healthy=(start+timedelta(days=2*serial)).isoformat(),
                                   date_fault=(start+timedelta(days=2*serial+1)).isoformat())
                    rows.append(row)
                    serial += 1
                    campaigns += 1
            plans[role][f"k{k}"] = {"population_masks": size, "sampled_masks": masks, "repeats": repeats, "rows": rows}
        if campaigns != len(seeds[role]):
            raise ValueError(f"Unused {role} seeds must be removed before registration")
    return {"schema_version": 1, "sampling": "uniform_without_replacement_with_fixed_mask_weights",
            "draw_seed": draw_seed, "namespace": namespace, "slots": slots, "roles": plans}


def registered_looks(mask_plan, campaign_counts):
    """Derive legal prefixes before observations. Include every tested look in the family size."""
    counts = list(campaign_counts)
    rows = mask_plan["rows"]
    if not counts or any(type(n) is not int or n < 1 for n in counts) or counts != sorted(set(counts)) or counts[-1] != len(rows):
        raise ValueError("Looks must increase to the registered campaign cap")
    return [{**mask_plan, "rows": rows[:n], "sampled_masks": len({row["mask_id"] for row in rows[:n]})} for n in counts]


def validate_independence(observations):
    """Check deployment identities on merged direct and validation receipts."""
    all_ids = [item["deployment_id"] for item in observations]
    if not all(all_ids) or len(all_ids) != len(set(all_ids)):
        raise ValueError("An independent deployment cannot supply multiple campaign receipts")


def observation_bands(plan, observations, limits):
    observations = list(observations)
    validate_independence(observations)
    expected = {row["seed"]: row for row in plan["rows"]}
    seen = set()
    bands = {seed: (limits, False) for seed in expected}
    for item in observations:
        seed = item["seed"]
        row = expected.get(seed)
        if (not row or seed in seen or
                (item["mask_id"], sorted(item["chosen"])) != (row["mask_id"], row["chosen"])):
            raise ValueError("Evidence does not belong to an independent, registered mask campaign")
        seen.add(seed)
        lo, hi = item["lo"], item["hi"]
        if lo is None and hi is None:
            continue
        if lo is None or hi is None or not limits[0] <= lo <= hi <= limits[1]:
            raise ValueError("Observed outcome interval is outside the registered range")
        bands[seed] = ((lo, hi), True)
    groups = defaultdict(list)
    for seed, datum in bands.items():
        groups[expected[seed]["mask_id"]].append(datum)
    return groups


def estimate(mask_plan, observations, *, outcome_bounds, alpha, family):
    """Estimate the external mean, weighting each planned mask equally across deployments."""
    lo, hi = outcome_bounds
    if not math.isfinite(lo) or not math.isfinite(hi) or not lo < hi or not 0 < alpha < 1 or type(family) is not int or family < 1:
        raise ValueError("Register finite outcome bounds, a confidence level and a family size")
    groups = observation_bands(mask_plan, observations, outcome_bounds)
    sampled = len(groups)
    population = mask_plan["population_masks"]
    if not 1 <= sampled <= population or sampled != mask_plan["sampled_masks"]:
        raise ValueError("Mask plan does not match its registered population")
    masks = {}
    for mask, data in groups.items():
        points = [bounds[0] for bounds, observed in data if observed and bounds[0] == bounds[1]]
        masks[mask] = {"lo": mean(bounds[0] for bounds, _ in data), "hi": mean(bounds[1] for bounds, _ in data),
                       "planned_deployments": len(data), "observed_deployments": sum(seen for _, seen in data),
                       "identified_deployments": len(points), "sample_variance": variance(points) if len(points) >= 2 else None}
    lower, upper = mean(b["lo"] for b in masks.values()), mean(b["hi"] for b in masks.values())
    stages = 1 if sampled == population else 2
    factor = math.log(2*stages*family/alpha)/2
    deployment_radius = (hi-lo)*math.sqrt(factor*sum(1/(sampled**2*len(v)) for v in groups.values()))
    # Hoeffding's sampling-without-replacement bound. Complete enumeration removes this term.
    mask_radius = (hi-lo)*math.sqrt(factor/sampled) if sampled != population else 0
    return {"mask_count": sampled, "population_masks": population, "masks": masks,
            "identification_on_sampled_masks": {"lo": lower, "hi": upper, "point": lower if lower == upper else None},
            "deployment_sampling_radius": deployment_radius, "mask_sampling_radius": mask_radius,
            "simultaneous_confidence": {"lo": max(lo, lower-deployment_radius-mask_radius),
                                        "hi": min(hi, upper+deployment_radius+mask_radius)},
            "confidence_level": 1-alpha, "family": family}


def pilot_repeats(pilot, *, decision_half_width, outcome_bounds, alpha, family, runner_minutes, pair_upper_minutes):
    """Describe a variance-based planning input and a distribution-free alternative."""
    if not 0 < decision_half_width or not 0 < alpha < 1 or type(family) is not int or family < 1:
        raise ValueError("Register a positive half-width, alpha and test family before sizing")
    masks = pilot["masks"]
    count = len(masks)
    population = pilot["population_masks"]
    complete = all(row["sample_variance"] is not None and row["identified_deployments"] == row["planned_deployments"]
                   for row in masks.values())
    width = outcome_bounds[1]-outcome_bounds[0]
    if not 1 <= count <= population or not 0 < width or not all(math.isfinite(v) for v in (*outcome_bounds, decision_half_width)):
        raise ValueError("A valid pilot and finite outcome limits are required")
    if not math.isfinite(runner_minutes) or runner_minutes < 0 or (pair_upper_minutes is not None and
            (not math.isfinite(pair_upper_minutes) or pair_upper_minutes <= 0)):
        raise ValueError("A finite budget and any supplied upper campaign cost must be valid")
    affordable = math.floor(runner_minutes/(count*pair_upper_minutes)) if pair_upper_minutes is not None else None
    family_factor = math.log(2*(1 if count == population else 2)*family/alpha)
    extra = 0 if count == population else width*math.sqrt(family_factor/(2*count))
    remaining = decision_half_width-extra
    planning = {"affordable_repeats_per_mask": affordable, "mask_sampling_radius": extra,
                "assumes_complete_outcome_identification": True}
    if remaining <= 0:
        return {**planning, "status": "mask_sampling_alone_exceeds_tolerance",
                "pilot_variance_repeats_per_mask": None, "distribution_free_repeats_per_mask": None}
    sufficient = max(1, math.ceil(width**2*family_factor/(2*count*remaining**2)))
    positive_variance = complete and any(row["sample_variance"] > 0 for row in masks.values())
    estimate_repeats = None
    if positive_variance:
        critical = NormalDist().inv_cdf(1-alpha/(2*family))
        estimate_repeats = max(1, math.ceil(critical**2*sum(row["sample_variance"] for row in masks.values())/(count**2*remaining**2)))
    return {**planning, "status": "planning_estimate" if positive_variance else "within_mask_pilot_variation_unidentified_or_zero",
            "pilot_variance_repeats_per_mask": estimate_repeats,
            "distribution_free_repeats_per_mask": sufficient,
            "distribution_free_affordable": sufficient <= affordable if affordable is not None else None,
            "runner_budget_at_upper_pair_cost":
                sufficient*count*pair_upper_minutes if pair_upper_minutes is not None else None}
