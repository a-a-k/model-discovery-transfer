# Train Ticket booking after one Order withdrawal

## Decision before the application experiment

The original research criterion is the same useful result at lower total cost or a better result at comparable cost. The strongest direct comparator checks the same graph for surviving replicas and compares external HTTP outcomes and SQL in the intact and fault windows, with identical traces, semantics, control quality, stopping and follow-up. It also detects the prior 109/115 lost confirmations. The topology-only prediction of zero additional losses is equivalent to the surviving-replica rule here. Charge both methods for preparation, discovery or inventory, setup, any failed attempts, tracing, interpretation, patching, verification and early stopping. There is no identified PBS-specific saving in this case.

Independent skeptic and lead verdicts are both **NO-GO for a PBS advantage claim** and **GO for the separately requested application diagnosis and repair check**. Neither a repair nor an improved residual on the repaired application proves predictive accuracy on the original application. No fitting, code change or new mixed-refresh forecast for PBS.

## Diagnostic hypothesis and intervention

In run 49223342548 Seat refreshed every 2 s and Security and Preserve every 30 s. Booking kept failing after Order membership converged. An attempt to connect to the withdrawn endpoint may tie up work and delay later operations. Sample Java stacks each second in the three outbound calls and link to unique synthetic accounts. Distinguish connect, lease, read and other waits. A missing sample does not exclude a short wait. Preserve request results and SQL even if the mechanism is different.

Change only the connection establishment timeout on the shared RestTemplate of Security and Preserve to the existing two-second external budget. This caps one attempt, leaves reads and pool acquisition alone and cannot by itself guarantee that an affected operation meets its deadline. Both arms use the same observer, original release libraries and pinned source. No write retries. This is a candidate mitigation under a study objective, not a documented upstream guarantee.

## Execution and interpretation

Four fresh GitHub-hosted deployments, one per arm per timing. Assign stock and bounded to lanes by run ID within timing. Target the two previously observed Security refresh offsets (5.424 and 24.189 s) by timing the start of traffic. These are scheduling targets, not observed exposure. Report actual refreshes for all three callers, stale contacts and the last exclusion. Do not pool phases or infer independent deployment replications from individual requests.

Use the same 29 s control and 29 s withdrawal windows with 460 searches and 115 unique bookings each. Remove the same logical Order replica out of three. Primary outcome per window is a correct booking response within 2 s and exactly one matching SQL order at the final audit. Also report search and booking acknowledgments, unacknowledged writes, duplicates, wrong acknowledgments, unknowns and changes from the ordinary audit to five discovery periods (150 s) after traffic. Later effects remain censored.

For a favorable paired interpretation require intact controls meeting the existing 99% objectives, stable client identities and comparable actual exposure. Look for fewer excess lost bookings and shorter waits after exclusion without worse search losses, duplicates, bad acknowledgments, unknowns or unacknowledged writes. A faster error alone is no improvement. Retain weak controls and conflicting outcomes. No outcome-dependent extension or early stopping. One deployment per cell tests a mechanism, not a general effect size.

## Results and interpretation

[Protocol and intervention before testing](https://github.com/a-a-k/model-discovery-transfer/tree/a1f19b1aec761a5095af84d740435f7b738e7fef) · [Four deployments](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49307379881) · [Audit and tables](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49315111227) · [Candidate change](../repair/bound-connect.patch)

Each control and each withdrawal window had 115 bookings. Success requires a valid confirmation within two seconds and one matching order. Excess loss is the difference between failures in the withdrawal and control windows. A late matching order still counts as a failed confirmation.

|Refresh timing|Version|Control successes|Withdrawal successes|Excess losses|No timely confirmation but matching order at +150 s during withdrawal|Intact control meets both 99% objectives|
|---|---|---:|---:|---:|---:|---|
|Early|Original settings|114|9|105|102|Yes|
|Early|Bounded connect|113|101|12|13|No|
|Late|Original settings|99|4|95|80|No|
|Late|Bounded connect|115|105|10|3|Yes|

The early runs last logged a first exclusion across all three callers 8.381 and 8.506 seconds after the withdrawal command. Both had six new connection attempts by Security to the withdrawn endpoint. No first connection attempt to that endpoint was observed from any of the three callers after its own logged exclusion. In each deployment exactly 81 bookings started after the last caller updated its list.

* With original settings, all 81 showed at least one sampled pool wait on the call from Preserve to Security. For every one of them the Security lookup of Order began after the external two-second deadline. All 81 timed out. None had a matching order at the ordinary audit 20 seconds after the workload ended. All 81 had one by the 150-second audit. The earlier deadline alone would have missed these effects.
* With the connection timeout, all 81 received timely confirmations and had matching orders. No pool wait was sampled for that call in this subset. All 327 and 325 searches in the respective subsets succeeded.
* The late runs had only 5 and 11 bookings after all callers logged exclusion. Respectively 3 and 11 succeeded. In the full late window, waiting was also visible at order creation. The two timings should remain separate.

[Booking and search outcomes](../results/booking-investigation/outcomes.csv) · [Stage evidence](../results/booking-investigation/stages.csv) · [Client timing](../results/booking-investigation/clients.csv) · [Control checks](../results/booking-investigation/pairs.csv)

The strongest evidence concerns backlog after address convergence. In the full early window, the longest observed Order lookup lasted 80.682 s with original settings and 2.058 s with the timeout. Counts of distinct bookings sampled waiting for a connection to Security were 97 and 2. The patch limits connection establishment in two shared clients at once. It does not isolate the individual contribution of either client. Socket headers identify callers and endpoints in aggregate. They do not map individual bookings to sockets. The logged factory is an interceptor wrapper. The stack samples show the kind of wait, without directly measuring pool capacity. A caller response event denotes the return of the HTTP execution step, without guaranteeing a valid business response.

There were no duplicate rows per synthetic document, incorrect positive confirmations or unknown final audits. Orders without timely confirmation persisted in both modified deployments. A client retry could be consequential. No retry or duplicate purchase was demonstrated. Train Ticket exposes account order queries, but we did not test user recovery following a timeout. The two-second objective belongs to this experiment.

### Decision after review

One weak control per pair and one deployment per cell prevent a confirmatory repair claim. In particular the late original control already lost 16 bookings. This evidence supports a candidate mitigation and a reproducible failure mode. The change has only been tested on the study branch.

The investigator and independent skeptic retain **NO-GO on superiority or verified forecast accuracy**. The unchanged structural model M0 implies zero excess when two replicas remain. It missed the observed excess in all four cells. There was no sealed M3 forecast for this mixed refresh profile. The discrepancy prompted the investigation. Stacks, network observations and database reconciliation localized the delays. Direct comparison of control, withdrawal and SQL detects the same symptom. [Job durations](../results/booking-investigation/job-durations.csv) include a failed build check, its correction and four deployments. They omit the earlier discovery, analyst effort and reporting. No comparative full-cost or time-to-detection claim follows.

The [archive](../results/booking-investigation/SHA256SUMS) contains the four compressed job records and derived tables. Stage timestamps in each booking are relative to its start. Client membership and network times are relative to the withdrawal command. Audit horizons are relative to the end of the load block.
