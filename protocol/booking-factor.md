# Budget for Train Ticket connection attempts

## Decision before testing

An engineering question follows from [late order creation in early pair 2](booking-repeat.md#why-the-early-result-missed-the-decision-rule). Does a shorter connect timeout in Security and Preserve reduce the additional loss of timely, correct bookings compared with the existing two-second setting? A shorter attempt could leave enough time for subsequent calls. It could also fail a recoverable request sooner. A timeout governs one connection attempt on the shared RestTemplate of each service. It does not govern the full call, remaining deadline, queue, or only calls to Order.

Investigator and independent skeptic record GO for this application experiment and NO-GO for a claim of PBS superiority. PBS stays unchanged. Direct inspection of the same healthy timings can select the same candidate. A direct surviving-replica check, HTTP and SQL outcomes, stacks and client routes have the same information. A comparison of useful accuracy or cost would require inventory or discovery, setup, failed runs, human diagnosis, implementation and verification under equal stopping opportunities. The application jobs alone cannot establish it.

## Candidate from prior control windows

Use only the 24 intact windows from [run 49524184922](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49524184922). Select the largest observed whole stage duration among the Preserve check, the nested Security lookup and the Preserve creation call, plus one millisecond for timestamp resolution. This is a conservative empirical proxy for the observed calls, not a TCP measurement or guarantee for new hosts. Before live testing, count how many healthy end-to-end bookings could absorb two additional waits of that length within 2,000 ms. Count each booking once. Do not add nested durations together. Do not tune on withdrawal outcomes.

## Comparisons

Use six fresh randomized blocks of four GitHub deployments at each refresh target (5.424 and 24.189 seconds after removal command). Assign a random permutation seeded with the run, timing and block. The four settings shorten neither client, Security only, Preserve only, or both. All four use identical probes, including a final HTTP interceptor to observe the host selected by the client. Only logical slot labels are retained. This observes a request target, not necessarily a new TCP connection. A missing mapping stays unknown. Unavailable route evidence limits interpretation and never excludes a booking.

Follow the [independent repeat](booking-repeat.md) for scheduling, serial preparation, protected control deadlines, withdrawal, eligibility, audits and outcomes. No new deployment or retry of measured traffic after a failure. Retain partial, missing and weak results. The primary comparison in each phase is both short versus both 2,000 ms. The two primary deployments must pass the original pair checks. Missing primary deployments preclude that phase's test. A missing or weak secondary deployment is reported against the affected descriptive comparison only.

A win means strictly fewer additional lost bookings relative to the intact control. A useful booking requires timely confirmation and one matching SQL record. Require six of six wins for the one-sided sign test with Bonferroni correction for both timings and no increase in either absolute or incremental search losses or orders without timely confirmation, plus the original control, timing, stability and integrity checks. Compare settings at fixed values of the other client descriptively, including interaction. No inferential claims for these secondary comparisons. Preserve every block, failure, identity check and runtime. Do not pool phases, switch the primary comparator, or extend the series based on results.

### Selection recorded before withdrawal

[Budget and mixed build check](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49532792781) covered 2,760 intact bookings. Longest recorded calls in milliseconds were 190 for verification, 82 for lookup and 157 for creation. Both short settings are 191 ms. The longest booking took 1,243 ms. All bookings fit arithmetically after adding two 191 ms waits, with at least 375 ms left. Each new job recalculates the setting from the checksummed archive, checks compiled constants and mounts the selected artifacts. Client route records report the configured value and a logical Order slot, without exposing addresses. These records do not measure the TCP timeout directly.

## Results

[Fixed design](https://github.com/a-a-k/model-discovery-transfer/blob/4dbd0f0f95c36c6ea6e24eec425985be6f2338b4/protocol/booking-factor.md) · [48 deployments](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49533088048) · [Report calculation](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49542903570) · [Archive](../results/booking-factor/SHA256SUMS)

All 48 jobs reached measurement. Every deployment reported the expected settings in the instrumented client. No passenger replacement was needed. Runner time summed to 77,722 seconds across deployments. Each row uses six deployments and 690 booking attempts per window. A loss means no valid confirmation within two seconds with exactly one matching order. The last column counts a subset of losses where the SQL order was present at the final audit despite no timely acknowledgment. All cells are retained, including weak controls.

|Refresh|Security ms|Preserve ms|Eligible deployments|Control losses|Withdrawal losses|Excess losses|Orders without timely confirmation after withdrawal|
|---|---:|---:|---:|---:|---:|---:|---:|
|Early|2,000|2,000|5/6|30|159|129|124|
|Early|191|2,000|5/6|2|95|93|56|
|Early|2,000|191|6/6|0|27|27|9|
|Early|191|191|6/6|0|18|18|0|
|Late|2,000|2,000|6/6|1|157|156|122|
|Late|191|2,000|6/6|0|121|121|83|
|Late|2,000|191|5/6|2|114|112|92|
|Late|191|191|6/6|0|24|24|0|

![Booking losses in 12 independent sets of four deployments](../results/booking-factor/factor.svg)

### Primary comparison

Both settings at 191 ms reduced excess booking losses relative to both at 2,000 ms in all six blocks per timing. The exact one-sided sign test gives 0.015625 in each phase, or 0.03125 after adjustment for two timings. The full decision differs by phase.

* Late refresh met all requirements. The median reduction was six per 115 bookings. The total reduction was 132 per 690, of which 104 came from block 3. In the other five blocks the reductions were 6, 3, 7, 6 and 6. The raw number of search losses fell from 81 to 13 per 2,760. The comparison passes without establishing that 191 ms is optimal.
* Early refresh did not meet all requirements. Block 4 at 2,000 ms lost 30 of 115 bookings even before withdrawal. In this deployment all 115 withdrawal bookings timed out and eventually matched orders. The median reduction across all six pairs was seven per 115. The large total is sensitive to this weak control.

### Which client matters?

Holding Security at 191 ms, shortening Preserve improved booking outcomes in all six blocks at each timing. The median reductions were four early and three late. Holding Preserve at 191 ms, shortening Security improved two early blocks and tied in four, with a median reduction of zero. It improved all six late blocks, with a median reduction of 3.5. One early Security-only deployment and one late Preserve-only deployment missed the control threshold. These are descriptive contrasts. The settings affect all outbound calls on each shared client.

The [last recorded stages at the two-second deadline](../results/booking-factor/deadlines.csv) help interpret the outliers. On the early Security-only deployment in block 2, 48 of 59 timeouts occurred between the return of verification and the start of creation. The same interval accounted for 115 of 115 timeouts in the weak early reference and 104 of 109 in the late reference in block 3. The observer cannot attribute that interval to one internal operation. Attributing the full effect to a TCP wait or to the connection pool alone would overstate the evidence.

### Residual failures with both settings at 191 ms

The [post hoc request audit](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49543308434) uses the host recorded by the last Spring HTTP interceptor. This is the logical target selected for a call, not proof that a fresh connection was opened. All original assignments and tests remain unchanged.

|Refresh|Creation targeted removed slot, losses/attempts|Creation targeted surviving slot, losses/attempts|No creation target recorded, losses/attempts|Client timeouts|Orders without timely confirmation|
|---|---:|---:|---:|---:|---:|
|Early|18/18|0/672|None|0|0|
|Late|23/23|0/666|1/1|0|0|

For all 41 failed bookings with a recorded creation target, Preserve selected the removed Order replica and the call raised an exception. The remaining booking (late block 2, index 624) returned HTTP 500 after 824 ms. No creation start was observed and no matching order was found. Its cause remains unresolved. After all three callers logged exclusion of the removed address, the observed losses with both short settings were 0/489 early and 0/55 late. Audit follow-up is limited to about 150 seconds after traffic.

The observed improvement helps distinguish two operational risks. A user may wait past the deadline while an order is eventually created, or creation may fail while an obsolete destination is still selected. The joint short setting removed observed instances of the first in these withdrawals. It did not prevent all instances of the second. No booking was retried. These findings support testing the setting in this workload. They do not establish a production default or the accuracy or cost advantage of PBS. Independent and lead review retain NO-GO for that research claim.

[Budget](../results/booking-factor/budget.json) · [All settings](../results/booking-factor/settings.csv) · [Paired results](../results/booking-factor/pairs.csv) · [Decision rules and tests](../results/booking-factor/phases.csv) · [Single-client contrasts](../results/booking-factor/effects.csv) · [Block-level interactions](../results/booking-factor/interaction.csv) · [Outcomes by window](../results/booking-factor/outcomes.csv) · [Client records](../results/booking-factor/clients.csv) · [Creation targets](../results/booking-targets/targets.csv) · [Individual residual failures](../results/booking-targets/residual.csv) · [Audit checksums](../results/booking-targets/SHA256SUMS)
