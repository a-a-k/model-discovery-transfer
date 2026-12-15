# Does the Order address list in Preserve affect booking failures?

Decision before new trials, 15 December 2026. In the [earlier investigation](booking-factor.md), 35 of 42 remaining losses started after the registry first reported two healthy slots and before Preserve logged removal. Start time differs from target selection. Registry visibility differs from the local Nacos cache. The previous data are exploratory only.

Investigator and independent skeptic both record **NO-GO on a PBS advantage**. The structural expectation of zero additional losses is identical to checking for surviving replicas in this scenario. Direct client logs plus HTTP and SQL expose the discrepancy with identical access and semantics. Comparing those options would require full measurement of inventory or discovery, preparation, tracing, human analysis, implementation, failed trials, verification, refresh overhead and early stopping. No PBS change, new research PoC, or claim of predictive or diagnostic superiority follows from these trials.

Both record **GO for the separately requested application diagnosis**. Test the cheapest built-in setting before considering code changes. Keep the timeout at 191 ms in both clients. In Preserve alone, use the named Order Ribbon property to refresh every 2 s, the existing Seat setting and the user deadline. Leave the comparison deployment at the 30 s default. This choice has no optimality guarantee. Faster refresh can shorten stale routing after registry convergence, at the cost of more list reads. No booking retries. A healthy backend with a stale routing entry is consistent with normal cache behavior. A bug would need evidence of a violated contract.

Use the [same matched withdrawal design](booking-repeat.md) with serial fixtures and the [same instrumentation](booking-factor.md). Randomly allocate the two lanes by run, phase and pair. The 24 fresh deployments cover two Security timing strata separately and six pairs per stratum. Six is the minimum for an all-wins one-sided sign test at 0.025 per stratum (1/64). Even five wins cannot pass. There is limited power for small effects. Preserve timing is an outcome. Check the deployed option, observed median interval closer to the assigned cadence than the alternative, unchanged Security and Seat cadences, and both timeout records. Record actual list observations in the 29 s fault window as a proxy for refresh work. Do not infer network traffic from these counts.

Compare extra losses (fault minus intact) among 115 bookings per window, from the withdrawal command, within 2 s and with exactly one matching SQL order at the final audit. Keep 460 searches per window. Require all six strict wins, the prior control, timing, identity and integrity checks, no increase in absolute or additional search losses or unconfirmed orders, and fewer creations targeting the withdrawn slot to support the mechanism. Retain missing, weak and discordant pairs without replacement. Report unknown target coverage and compare choices by actual interceptor timestamp relative to registry and Preserve observations. No classification by eventual outcome. Also show the earlier 191/191 data with the same denominators separately. A change in the application cannot demonstrate a gain in PBS accuracy.

## Results

[Registered design](https://github.com/a-a-k/model-discovery-transfer/blob/3a535eac19f0e20a09fa6640fafcb35368c6a8f1/protocol/booking-refresh.md) · [Deployments](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49549435879) · [GitHub calculation](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49558532329) · [Archive checksums](../results/booking-refresh/SHA256SUMS)

The two-second setting did not meet the improvement criterion. In 23 measured deployments both clients kept the 191 ms connect timeout. The targeted JVM setting in Preserve was `-Dts-order-service.ribbon.ServerListRefreshInterval=2000`. The [Ribbon updater](https://github.com/Netflix/ribbon/blob/v2.3.0/ribbon-loadbalancer/src/main/java/com/netflix/loadbalancer/PollingServerListUpdater.java) implements periodic updates. The [Nacos adapter](https://github.com/alibaba/spring-cloud-alibaba/blob/2.2.7.RELEASE/spring-cloud-alibaba-starters/spring-cloud-starter-alibaba-nacos-discovery/src/main/java/com/alibaba/cloud/nacos/ribbon/NacosServerList.java) reads healthy instances when queried. The [client observations](../results/booking-refresh/clients.csv) verify the two cadences. These observations alone establish no violation of a discovery guarantee.

### Matched deployments

Every row uses complete pairs, including weak controls. In the archive, stock means 30 s and bounded means 2 s for the Preserve list. Both have the same modified timeout. Early and late refer to Security refresh timing. Losses include incorrect or missing confirmations, delays past two seconds and SQL mismatches.

|Timing|Preserve interval|Bookings per window|Intact losses|Withdrawal losses|Extra losses|Removed creation target|Orders without timely confirmation after withdrawal|Search losses after withdrawal|List observations|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|Early|30 s|690|1|15|14|15|0|17/2760|6|
|Early|2 s|690|0|116|116|7|109|94/2760|88|
|Late|30 s|575|0|22|22|20|1|12/2300|5|
|Late|2 s|575|18|117|99|5|112|156/2300|73|

Early had two strict wins, two ties and two losses in six pairs. Median reduction was zero, adjusted one-sided p = 1. Late had four wins in five complete pairs. The shorter-interval deployment in late pair 2 already lost 18 of 115 intact bookings. In late pair 5, the [30 s job](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49549435879/job/152559371793) timed out registering a test user during warm-up. Its paired 2 s job lost one booking after withdrawal. The late test is undefined. The withdrawal count fields in phases.csv cover all measured jobs. Use paired-settings.csv for equal denominators.

[All measured deployments](../results/booking-refresh/settings.csv) · [Matched totals](../results/booking-refresh/paired-settings.csv) · [Pair plot](../results/booking-refresh/pairs.svg) · [Pair contrasts](../results/booking-refresh/pairs.csv) · [Decisions](../results/booking-refresh/phases.csv) · [Runner time](../results/booking-refresh/job-durations.csv)

### Where the deadline expired

In early and late pair 2, the two faster-refresh deployments accounted for 109 and 112 timeouts after withdrawal. All 221 had matching SQL orders by the first audit. Neither deployment targeted the withdrawn replica for creation. In the [post hoc audit](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49559105810), 108 and 111 deadlines respectively passed after verification returned and before order creation began. The other two passed after the create response. Across the 115 attempts per window the median interval between these calls rose from 657 to 4820 ms early and from 1067 to 5039 ms late. These deployments were slow even before withdrawal. The data cannot establish that faster refresh caused the delays.

The [booking code](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-preserve-service/src/main/java/preserve/service/PreserveServiceImpl.java#L52-L170) retrieves contacts, trip details and travel information and assigns a seat during that interval. The observer cannot separate these calls or local waiting. Prioritize measuring those boundaries before recommending any new configuration. No change to Sheaft or evidence of a specific implementation defect follows from this result.

[Deadline counts and medians](../results/booking-refresh-audit/deadlines.csv) · [SQL outcomes](../results/booking-refresh/outcomes.csv) · [Call stages](../results/booking-refresh/stages.csv) · [Current target observations](../results/booking-refresh/windows.csv)

### Earlier observations revisited

In the [earlier 191 ms deployments](../results/booking-refresh/previous.csv), 17 of 188 early and 18 of 620 late bookings **started** between registry and Preserve exclusion and failed. By interceptor time, 17 of 186 early and 20 of 618 late **creation choices** fell in that interval and failed. Each of those 37 choices selected the removed address. Four more had selected it before observed registry exclusion. The last failure has no recorded creation target. These timestamps are operational observations with different logging and polling delays.
