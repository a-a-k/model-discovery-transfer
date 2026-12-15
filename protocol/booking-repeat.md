# Independent repeat of the Train Ticket booking check

## Before measurement

The user requested a repeat after inspecting the [incomplete series and its technical follow-up](booking-replication.md). Run one fresh 24-job GitHub Actions matrix with the [original design and decision rule](https://github.com/a-a-k/model-discovery-transfer/blob/a753beaa549ba2299b6fb036df1158c580eedd7e/protocol/booking-replication.md). Keep both earlier datasets separate. Report the result regardless of direction, including every preparation failure. No replacement deployments or optional extension. Inference here concerns this new series alone.

Both investigator and independent skeptic record GO for this engineering repeat and NO-GO for an advantage claim about PBS. We test whether the same two-second connect timeout in both Security and Preserve reduces excess lost bookings by limiting persistent waits during withdrawal of one of three Order instances. The PBS structural projection and the direct surviving-replica check both imply zero excess. Direct monitoring has the same HTTP, SQL, stack and routing observations. Both methods must allow equivalent early stopping and charge preparation, failures, discovery or inventory, instrumentation, diagnosis, all series and verification, including human effort. No PBS modification or complete cost comparison is made.

## Preparation adjustment only

The preceding setup failures were two read timeouts and one server error on contact creation. The cause is unknown. Prepare passenger contacts serially in both arms, outside the timed stream. On a transport error, timeout or HTTP 5xx for contact creation, abandon that synthetic contact, create a new account and new document for the same slot once, and record the original incident and replacement status without identifiers. Abort on another failure. An ambiguous write is never repeated for the original identity. No measured request is retried. Save the incidents and elapsed fixture preparation time, including partial progress on failed deployments.

## Fixed comparisons

Randomly assign original and bounded versions within six pairs at each Security refresh target (5.424 and 24.189 seconds). Use the same release, setup checks, victim, continuous 575/29 operations per second, 575 control requests, 40 separate transition requests and 575 post-command requests. Check 460 searches and 115 bookings in each main window, the two-second deadline and SQL at 20 and 150 seconds after traffic.

For each timing compare the increase in failed or late bookings from control to withdrawal. A strictly smaller increase wins. Use the same one-sided paired sign test and two-phase Bonferroni correction. All six pairs must be present and all six must improve. Also apply the original 99% control objectives, timing and identity checks, SQL integrity checks and no increase in either absolute or excess search losses or unconfirmed orders across the six pairs in that phase. A favorable booking test alone cannot meet the full rule. Keep the post-exclusion subset descriptive.

## Results

[Design before testing](https://github.com/a-a-k/model-discovery-transfer/blob/cb840659987b6b4a093796e08aa5bd16558ce17b/protocol/booking-repeat.md) · [24 GitHub deployments](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49524184922) · [Automated reconciliation](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49530395344) · [Timeout patch](../repair/bound-connect.patch)

All 24 jobs finished. All 12 pairs passed the deployment, timing, control and SQL checks. Every control booking received a timely confirmation and had exactly one matching order. No replacement passenger was needed. This run cannot establish why the earlier preparation errors occurred. Total deployment time summed over concurrent jobs was 37,510 runner seconds, excluding analysis and human effort.

Each phase had six independent deployment pairs. Each arm contributed 690 withdrawal bookings and 2,760 searches. A lost booking means there was no valid confirmation within two seconds with a matching order at the final audit. A booking without timely confirmation can still have a matching order. The latter count is a subset of losses.

|Security refresh target|Original losses|Losses with patch|Original orders without timely confirmation|With patch|Pairs improved|Adjusted one-sided p|Full rule|
|---|---:|---:|---:|---:|---:|---:|---|
|Early, 5.424 s|451/690|57/690|415|14|5/6|0.21875|Not met|
|Late, 24.189 s|414/690|75/690|328|37|6/6|0.03125|Met|

![Booking loss changes for each independently deployed pair](../results/booking-repeat/pairs.svg)

The chart checks apply to deployment quality. The decision also depends on paired improvement, search and order outcomes. The one-sided sign test uses the six pairs per phase as independent units. Unadjusted p-values were 0.109375 and 0.015625 respectively. The reported adjustment covers the two prespecified timings within this repeat. No requests or runs from earlier series enter the test.

* Late refresh met the registered rule. Reductions ranged from 6 to 99 lost bookings per 115, with a paired median of 54.5. Search losses fell from 15 to 13. Orders without timely confirmation persisted, including 23 in one modified deployment.
* Early refresh showed lower total booking losses, with a median reduction of 95 per pair. In pair 2 losses increased from 9 to 12, and orders without timely confirmation from 0 to 5. Search losses were 13 on both versions, but the increase over control was 12 versus 13. This also failed the no-increase rule. The difference of one search does not by itself establish a regression.

### After the last caller removed the withdrawn address

|Timing|Original booking losses|Losses with patch|
|---|---:|---:|
|Early|329/495|0/489|
|Late|37/66|0/55|

These are subsets of the above windows, with exposure lengths determined by observed client logs. Each failed original booking in these subsets had a sampled connection pool wait when Preserve called Security, timed out and had a matching SQL order by the final audit. This supports persistent interference from earlier calls. The two clients were changed together. The individual contribution of each is unresolved. The late subset is short. Zero observed losses after address removal does not establish a guarantee for future withdrawals.

### Interpretation for PBS

The late result supports the joint application timeout intervention under these conditions. The unchanged structural projection expected zero additional losses in the entire withdrawal window. The measured increases were positive in both versions. The discrepancy prompted the investigation, and the network, stack and SQL evidence helped explain it. A direct comparison of control and withdrawal with the same observations also exposes the failure. The investigator and independent skeptic retain NO-GO on a claim of PBS superiority in accuracy or cost.

[Individual pairs](../results/booking-repeat/pairs.csv) · [Statistical decisions](../results/booking-repeat/phases.csv) · [Observed counts](../results/booking-repeat/observed.csv) · [Window outcomes](../results/booking-repeat/outcomes.csv) · [Deployment checks](../results/booking-repeat/deployments.csv) · [Client events](../results/booking-repeat/clients.csv) · [Stack samples by stage](../results/booking-repeat/stages.csv) · [Passenger setup](../results/booking-repeat/preparation.csv) · [Runner times](../results/booking-repeat/job-durations.csv) · [Checksums](../results/booking-repeat/SHA256SUMS)

## Why the early result missed the decision rule

[Post hoc archive audit](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49531402750) · [Per-deployment evidence](../results/booking-early-audit/by-deployment.csv) · [Matched schedule positions](../results/booking-early-audit/positions.csv) · [All 115 booking positions per version in pair 2](../results/booking-early-audit/pair-2.csv)

The registered test asks how consistently the patch helps across fresh deployments. Individual requests on a runner share a client pool and a single withdrawal. The independent units are the six deployment pairs. The changes in lost bookings, expressed as reductions per 115, were +95, −3, +4, +101, +102 and +95. A 102-booking improvement and a four-booking improvement each count as one win. Under equal independent chances of winning or losing, seven of 64 sign sequences have at least five wins. That gives 0.109375 one-sided, or 0.21875 with the two-timing correction. The phase also missed a secondary rule. Search losses were 13 on each version, with one control loss on stock and zero on bounded. The increases were therefore 12 and 13. These are separate checks.

### What happened in pair 2

Both intact windows passed all 115 bookings and 460 searches. All losses during withdrawal occurred on operations started before the last logged exclusion. Later operations succeeded on both deployments (83/83 original and 82/82 bounded). Of 115 scheduled booking positions, 97 succeeded on both, three failed on both, six failed only on the original and nine only on bounded. These are matching positions on separate deployments with distinct passengers.

|Evidence from the withdrawal window|Original|Bounded|
|---|---:|---:|
|Security first logged exclusion, seconds|5.322|5.263|
|New Security connection attempts to the removed address|2|6|
|Longest observed Security lookup of Order, ms|46|2,023|
|Order creation started after the 2 s user deadline|0|6|
|Failed bookings with an exception during creation|9|7|
|Failed bookings with a matching order by the final audit|0|5|
|Total failed or late bookings|9|12|

On the original deployment eight order creation calls ended with a route error and one received no HTTP response. The bounded deployment had six socket timeouts and one missing HTTP response during creation. Another five calls created matching orders too late. For example, at position 638 the lookup alone took 2,023 ms. Creation started at 2,113 ms and its HTTP execution returned six milliseconds later. SQL showed a matching order. Of six late starts of creation, five matched orders and the sixth (position 675) ended with a socket timeout already counted among the seven exceptions.

The connect timeout bounds a single connection attempt. A two-second setting can consume the entire external two-second deadline before the order is submitted. In the four early original deployments with 107–109 losses, sampled pool waits on the call to Security affected 98–100 bookings. Original deployments 2 and 3 showed no such samples and lost 9 and 11. This distinguishes an intermittent backlog from failures during the switching interval. It does not establish why the number of attempts differed. Attempts are measured per caller, without a per-booking socket identifier. They may also change as a consequence of the intervention. No pairs were excluded or rescored.

A future mechanism check could independently vary the timeout in Security and Preserve, preserve the same external deadline, and record the remaining time and selected endpoint per call. It should track late commits separately and avoid blind retries. No additional deployment was used for this audit.
