# Prospective validation of Order Other in Train Ticket

[Registration](../../protocol/order-other.md) · [Frozen assignments](../../protocol/order-other.json) · [GitHub Actions run 51130189435](https://github.com/a-a-k/model-discovery-transfer/actions/runs/51130189435) · [Code at registration](https://github.com/a-a-k/model-discovery-transfer/tree/ef6c424f7a03240517150b9fa5946cf5271d9b72)

All 20 fresh deployments ran once on 22 December 2026. No missing controls, rejected deployments, replacements, measured retries or result-dependent stopping. The historical forecasts remain unchanged. This directory is separate from the 112,500 repeated windows.

## Outcomes

| Test block | Deployments | Valid searches within 2 s | HTTP bookings | Valid bookings within 2 s with SQL match | SQL matches at 20 s | SQL matches at 150 s |
|---|---:|---:|---:|---:|---:|---:|
| Intact before intervention | 20 | 9200/9200 | 2300/2300 | 2300 | 2300 | n/a |
| Intact comparator | 6 | 2760/2760 | 690/690 | 690 | 690 | 690 |
| Only Order Other stopped | 6 | 2760/2760 | 0/690 | 0 | 0 | 0 |
| Six stopped, sampled disagreements | 8 | 3220/3680 | 0/920 | 0 | 0 | 0 |
| After restoration | 20 | 9199/9200 | 2298/2300 | 2298 | 2300 | n/a |

**Isolated withdrawal.** Every pair lost all bookings when only Order Other was stopped. The 690 losses comprised 503 timeouts and 187 HTTP 500 responses. No matching order was found by either audit. Search survived. All 690 recovery bookings in the isolated withdrawal arm succeeded. The one-sided sign probability is 1/64, or 0.03125 with Bonferroni correction for two questions. All 60 standalone Security probes returned HTTP 403, including controls. They provide no evidence about any particular internal call.

**New sets.** The original and corrected booking rules differ on 376,326 of 18,003,208 six-instance sets absent from the two input archives. In eight independent draws from these disagreements all 920 HTTP booking outcomes were failures (574 timeouts and 346 HTTP 500). The observed conditional decrease in mean absolute error was 1. Elsewhere it is identically zero. The estimated decrease under uniform sampling of the full unseen frame is 2.0903 percentage points, the maximum possible for this change. Its one-sided 97.5% Hoeffding lower bound is 0.08294 points under independence. The unit is the set. The estimate is neither an availability change in the application nor a correction to the historical mixed mean gap. Weighting by operational outage frequencies could give another result.

Set 2 also lost all 460 searches. Both rules predicted search success. After recovery one search and two bookings exceeded the deadline, with all 115 orders matched in SQL. This set was retained. No post-intervention search gate applied to the six-instance test.

**Post-execution review.** Investigator and independent skeptic both accept the two scoped validation results and reject any claim of PBS superiority over an equally informed direct presence check. The additional service requirement explains the prediction change. The graph already contained the dependency. No change was made to the graph algorithm. The two rules used the same budgets, inputs and stopping. The 20 four-CPU jobs used 37,360 runner-seconds over a 2,602-second span, including setup, measurements, audits and restoration. These are shared costs. Discovery, human effort and comparative implementation costs were not measured in this follow-up.

## Reproduction

From the repository root, run `python study/order_other_report.py` using Python 3.11 or later with assertions enabled. This offline check verifies the frozen assignments, observation counts, control requirements, live intervention receipts and reported statistics. The live workflow verifies identities and retains aggregate boundary counts. The compact archive cannot reconstruct per-request traces.

- `observations/` contains each job's result.json named by the assigned cell.
- `preparation.json` combines the 120 preparation reports. There were no contact replacements.
- `jobs.json` contains GitHub job IDs, times and conclusions. `summary.json` is the checked report.
- `source-sets.json` retains the two six-instance sets from the model-source run for independent sampling checks alongside the archived repeated sets. Input hashes are in the frozen assignments.

