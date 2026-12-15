# Reproducibility of the Train Ticket connection timeout intervention

## Decision before new deployments

This is a separate engineering replication of the [original application check](booking-investigation.md), authorized after its results. Hypothesis: bounding connection establishment in Preserve and Security reduces the additional number of unconfirmed bookings during an Order withdrawal by reducing outstanding calls and downstream waits. The only application intervention remains the [two-second connect timeout](../repair/bound-connect.patch). No retries of bookings, refitting, simulator changes or new M3 predictions. The historical deployments are excluded from the replication.

Lead and independent skeptic both record GO for the application replication and NO-GO for the original claim of superior PBS accuracy at comparable cost or the same useful result at lower cost. A direct check for a surviving replica implies the same zero incremental loss as the structural projection M0. With identical service knowledge, control and withdrawal, HTTP, SQL, stacks and network data, direct monitoring can find these symptoms. A cost comparison would charge discovery or inventory, design, instrumentation, setup, all failed attempts, human diagnosis, remedy and verification, allowing the same early stopping. These runs measure the application intervention only. Workflow time is partial accounting.

## Protocol

Use the previous release, one fresh public GitHub Actions runner per deployment, fixed Order slot c out of three, same traffic, client refresh periods, two warmups, follow-up and instrumentation on both arms. For each target timing use six independent deployment pairs. A deterministic pseudorandom draw seeded by the assigned GitHub run ID, timing and pair number places the two arms in lanes a/b. Keep every assignment, never replace a weak control or stop on a favorable outcome. A missing deployment prevents confirmation in its phase.

A request that starts immediately before withdrawal may finish after it. In the previous early bounded deployment the two failing control bookings started 356 and 54 ms before the command. In the late stock deployment failures also started more than two seconds before the command. Preserve the old results. In the new stream separate these cohorts by predetermined index:

* 575 control arrivals over 29 s (460 searches, 115 bookings).
* 40 arrivals on another travel date (32 searches, 8 bookings). This is the smallest whole 4:1 mix covering a two-second deadline at 575/29 operations per second, about 2.017 s. Keep these outcomes separate, with no idle interval.
* Issue the withdrawal at the next arrival, then observe the same 575-operation sequence as control over 29 s with distinct customers and inventory. Check actual start times against the command, including every control start plus two seconds. Keep the two-second deadline, the ordinary SQL audit and another at least 150 s after traffic.

Retain the prior Security address removal targets at 5.424 s (early) and 24.189 s (late). Require its first logged exclusion within one operation deadline of its target and within one deadline between paired arms. Other clients refresh independently. Record all exclusion times, require stable identities, initial membership of three, observed exclusion without reappearance by all three callers, unchanged victim and full delivery. Comparison after the last exclusion is descriptive with its own denominator. A logged address change alone does not prove an individual socket used it.

## Decision rule

A useful booking has a valid response within two seconds plus exactly one matching SQL order at the final audit. Compare post-withdrawal lost bookings minus control losses in each deployment. A win requires a strictly smaller increase with the patch. Keep all assigned pairs per phase. Use the one-sided exact binomial upper tail with six pairs and null win probability 1/2, counting ties as non-wins. Two timings give a Bonferroni threshold of 0.025 per phase. Six is the smallest number allowing a positive result even with unanimous improvement (1/64, versus 1/32 for five). This is a low-power reproducibility check. Individual requests are not independent replications.

For a strict result in a phase also require both controls in every pair to meet 99% separately for search and audited booking, valid timing and deployment checks, and no duplicate, wrong positive acknowledgment or unknown final audit in any window. Within a phase, compare sums over the six equal-sized deployments. Require no increase in either raw post-withdrawal losses or excess over control for search and for unacknowledged matching orders. Report the transition cohort separately. Record per-stage waits and later writes as mechanism evidence. Never select a subset for the test or pool phases. Any failure of the checks limits the interpretation even with a small p-value.

## Technical follow-up declared after the setup timeout

[Job 152424806488](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49510823070/job/152424806488) stopped while preparing a passenger contact for warm-up. The 24 s HTTP setup timeout preceded the measured traffic. [Job 152424806241](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49510823070/job/152424806241) returned HTTP 500 on the same setup endpoint during warm-up. Both lanes were assigned stock. Keep both missing cells in the original series. For a setup failure before measurement only, repeat the entire affected pair on two fresh runners once with a new run ID and fresh lane assignment. Keep the original application and timeout settings, workload and observations. Report this as a separate technical follow-up without contributing to any primary decision or replacing a weak control. Do not retry the ambiguous write on the same database.

## Primary results

[Locked protocol](https://github.com/a-a-k/model-discovery-transfer/blob/a753beaa549ba2299b6fb036df1158c580eedd7e/protocol/booking-replication.md) · [Deployment run](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49510823070) · [Reconciliation](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49518533627) · [All assignments and runner times](../results/booking-replication/job-durations.csv)

Of 24 deployments, 21 reached measurement. In addition to the two preparation failures above, the [bounded deployment in early pair 3](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49510823070/job/152424806389) also timed out while creating a passenger contact for warm-up. These three setup failures have no measured withdrawal outcome. Late pair 5 has data for the bounded deployment only (10 losses in 115). Its data remain in the archive.

All ten complete pairs passed the deployment and control checks. None of their control bookings failed. Actual Security exclusion times differed by less than 75 ms within each pair. Each row below covers five complete pairs, with the original value followed by the value with bounded connection establishment. The two phases are separate.

|Timing|Fewer lost bookings|Lost or late bookings per 575|Matching orders without timely confirmation per 575|Search losses per 2,300|Lost bookings starting after all three callers logged exclusion|
|---|---|---|---|---|---|
|Early|4 wins and 1 tie|347 → 42|314 → 7|13 → 13|247/409 → 0/406|
|Late|5 wins|467 → 53|419 → 21|13 → 14|52/55 → 0/55|

![Excess booking losses per independent deployment pair](../results/booking-replication/pairs.svg)

The post-exclusion subset is nested in the withdrawal window. For every failed original booking in this subset in either phase, a stack sample showed a wait for a connection from Preserve to Security, the client timed out, and the final audit found one matching order. This signal was intermittent. In early pair 2 neither deployment showed a sampled pool wait at that step, and both lost 10 bookings. Three orders lacked timely confirmation on the modified deployment and none on the original. A lower loss rate across deployments does not guarantee improvement in every case.

The SQL horizon matters. Among bookings started in the withdrawal window, 209 early and 418 late matching orders on the original deployments first appeared between the two audits. No such changes were observed on their bounded counterparts. Even with the timeout, some orders still lacked a timely confirmation. There were no duplicate rows per synthetic passenger document, incorrect positive acknowledgments or unknown final outcomes in the complete pairs. No purchase was retried.

The [earlier control audit](../results/booking-replication/previous-controls.csv) confirms that both failed bookings in the original early bounded control overlapped withdrawal. Eight of 16 failures in the late stock control had deadlines before the command. The protected window addresses overlap only. [Transition rows](../results/booking-replication/outcomes.csv) are kept separate.

### Limits on inference

Both timing profiles lack the sixth complete pair. The registered decision therefore remains unconfirmed and the primary p-values are undefined. The late phase also had one more search loss with the patch, failing the no-increase rule. This small difference alone does not establish a search regression. The observed decrease in booking losses and the reduction in sampled waits support the proposed mechanism. The design cannot isolate Security from Preserve or rule out all other causes of long calls. The deadline is specific to this workload.

[Pair contrasts](../results/booking-replication/pairs.csv) · [Observed totals](../results/booking-replication/observed.csv) · [Formal decisions](../results/booking-replication/phases.csv) · [Controls and timing](../results/booking-replication/deployments.csv) · [Stack evidence](../results/booking-replication/stages.csv) · [Client lists and attempts](../results/booking-replication/clients.csv) · [Archive checksums](../results/booking-replication/SHA256SUMS)

## Separate technical follow-up

[Four new deployments](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49515400632) · [Reconciliation](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49520974816) · [Pairs](../results/booking-setup-followup/pairs.csv) · [Deployment records](../results/booking-setup-followup/deployments.csv) · [Checksums](../results/booking-setup-followup/SHA256SUMS)

Both repeat pairs passed the control and timing checks. All four control windows had 115 timely and correct bookings. The contact failures did not recur on these fresh deployments. Their cause remains unknown.

|Repeat|Timely correct bookings per 115 after withdrawal, original → bounded|Orders without timely confirmation, original → bounded|Post-exclusion losses, original → bounded|
|---|---|---|---|
|Early 3|7 → 104|104 → 4|83/83 → 0/82|
|Late 5|68 → 104|16 → 3|6/10 → 0/4|

Search losses were 3 of 460 on both early deployments and 2 versus 3 of 460 in the late pair. The repeated deployments are independent observations reported outside the primary test. They reinforce the observed direction of the booking effect while leaving the original decision unchanged.

## What this establishes about PBS

The discrepancy with the unchanged structural projection prompted a useful investigation. Network events, sampled stacks and SQL linked delayed confirmations to waits in a shared client pool. The connection timeout in two services reduced the persistence of this symptom in observed deployments. The external confirmation gap during withdrawal remains. Changing the application cannot establish accuracy of the old forecast for its original behavior. A matched direct test with the same observations would detect this gap too. The lead and independent skeptic retain NO-GO on a PBS advantage in accuracy or full cost. No comparative human or early stopping costs were measured. No upstream code was changed.
