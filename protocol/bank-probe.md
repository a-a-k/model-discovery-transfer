# Fineract gateway check duration

Registered before the runs. The earlier [gateway observations](five-diagnostic-notes.md#fineract) motivate one engineering test. With Sheaft and the API unchanged, does a shorter wait for the health check to connect remove a stopped replica sooner and reduce additional unsuccessful user operations?

Investigator and independent skeptic both record GO for this requested application check and NO-GO for a PBS advantage. The structural projection is zero extra losses with two surviving copies, equivalent here to checking that a replica survives. Direct HAProxy statistics, route logs, client outcomes and the SQL audit with the same timing and architecture knowledge diagnose the same problem. A comparative claim would require equivalent preparation, discovery or inventory, acquisition, analysis, changes, verification, failures, personnel and runner time, including early stopping. No PBS change, new method or superiority claim.

## Intervention

An [HAProxy check](https://docs.haproxy.org/3.0/configuration.html#4-timeout%20check) can wait for a connection and then read a response. Both arms use a separate checking backend and [track](https://docs.haproxy.org/3.0/configuration.html#5.2-track) each corresponding server in the user backend. User connections keep their 2 s budget. Only the probe connection limit differs. For each interval (1 s or 2 s) use the interval itself versus 108 ms. Both arms explicitly set the check read timeout to the interval. This contemporaneous reference isolates the check connection budget and differs from the historical single backend with implicit check timeout.

36,000 ms × 3 / 1,000 = 108 ms. At equal traffic shares this is one expected deposit offered to one replica during the wait for a connection. This scale excludes time until the next check. It is neither an upper bound on losses nor a deployment recommendation. Verify actual check durations, outcomes and status propagation. Monitor all slots for spurious failures. Record healthy check durations and control failures. Count the gateway removing a healthy slot or an increase in its failed-check counter as an adverse outcome.

## Design and decision

Use six randomized pairs of fresh GitHub-hosted deployments for each interval. Allocate two lanes within each pair using the run ID, interval and pair. All 24 use the old workload and fixed first replica. Each complete deployment offers 4,000 reads and 1,000 deposits in 36 s intact, then the same operation mix and order during withdrawal. Keep the 2 s application deadline. Use the original assigned windows including boundary requests. Report control completions crossing the command and check false removals before and after. Reconcile each deposit against its receipt and SQL at least 20 s after traffic. No request retries or replacement deployments.

The primary outcome within each interval is additional losses per 1,000 operations at this fixed mix, withdrawal minus intact. Show reads and deposits separately. Count missing correctness evidence as unsuccessful and flag missing audits. Record unacknowledged commits, incorrect acknowledged writes and duplicates. Require all six pairs complete and strictly better, 99% intact success per operation in each deployment, valid routing and SQL evidence, no spurious removals, no increase in unacknowledged commits and no incorrect acknowledgments or duplicates. Use the one-sided sign test counting ties against the change and Bonferroni correction across two intervals. Six pairs are the minimum for an all-win adjusted p below 0.05 (0.03125).

Report the first failing check type and duration, estimated start bounds, last UP to first DOWN bounds for probe and traffic, command to container exit and failures by selected destination. Compare median check duration and median live DOWN upper bound across paired differences. A shorter check alone cannot establish user benefit. Check phase varies naturally across independent deployments. Preserve all observed phases and incomplete pairs. Do not infer a specific mechanism for an unobserved target, or extrapolate SQL results beyond the audit.

### Timestamp resolution note during collection

After seeing a first fault-window start at −0.211 ms in the job log, the report records both the raw timestamp sign and a resolution-aware check. The k6 callback posts the command before recording Date.now() at integer milliseconds. The command worker records fractional milliseconds. A negative difference strictly above −1 ms cannot establish reversed execution. Keep the registered assigned cohorts, retain the raw sign flag and count the ambiguous timestamps. A difference of −1 ms or earlier still fails the timing check. This reporting correction was made after seeing initial logs.

## Results

[Design at launch](https://github.com/a-a-k/model-discovery-transfer/blob/118ec7ca48e54ce8173115ac521c74634e02a36a/protocol/bank-probe.md) · [24 deployments](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49563849766) · [Report calculation](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49565678759) · [Checksums](../results/bank-probe/SHA256SUMS)

The shorter budget reduced the wait when the connection attempt ran to its timeout. It cannot remove the wait until the next scheduled check. Neither interval met the user-outcome decision rule. Sheaft and the Fineract application were unchanged. HAProxy 3.0.32 ran on all deployments.

### Timing and losses

Each row contains six fresh deployments. Counts are unsuccessful operations by assigned cohort. Each intact and withdrawal window per row contains 24,000 reads and 6,000 deposits. Check duration is the median first failed probe duration. DOWN is the median time from command to the first poll reporting the server down, an upper bound on actual detection time. Times are in milliseconds.

|Check interval|Probe connect budget|Check duration|DOWN|Intact read losses|Withdrawal read losses|Intact deposit losses|Withdrawal deposit losses|
|---|---:|---:|---:|---:|---:|---:|---:|
|1 s|1,000|1,000|1,397|0|309|0|40|
|1 s|108|108.5|630|6|158|203|21|
|2 s|2,000|2,000.5|3,063|1|665|160|98|
|2 s|108|108.5|1,152|8|240|228|34|

[Operation totals](../results/bank-probe/totals.csv) · [Each assigned window](../results/bank-probe/windows.csv) · [Per-deployment probe timing and health flags](../results/bank-probe/deployments.csv)

In ten pairs both checks ended in L4TOUT. Each time the 108 ms arm marked the server down earlier and had fewer additional losses. In the other two pairs the reference check got an error before its timeout (SOCKERR at 75 ms in 1 s pair 2 and L4CON at 0 ms in 2 s pair 4). Reference detection was earlier in both. This breakdown is exploratory. Check timing relative to the stop varied between hosts. No new failed attempts started after the first observed DOWN. Probes and traffic first showed DOWN in the same poll. No spurious exclusion of a healthy slot was observed.

### Decision

|Interval|Strict wins on extra losses|Median paired reduction per 1,000|Median paired reduction in DOWN time|Pairs passing all validity checks|Adjusted p|
|---|---:|---:|---:|---:|---:|
|1 s|5/6|7.6|768 ms|4/6|0.21875|
|2 s|5/6|18.3|2,020 ms|2/6|0.21875|

The [paired contrasts](../results/bank-probe/pairs.csv) use withdrawal minus intact losses within each deployment. The medians of paired differences can differ from differences of medians. Both [tests](../results/bank-probe/decisions.csv) include all assigned pairs. Even before applying the quality checks, neither reaches the required six wins. Using the raw timestamp sign would leave four valid pairs at 1 s and one at 2 s. No wins or outcome counts depend on this flag.

Three intact deployments exceeded 1% deposit losses. The 1 s short arm in pair 4 lost 203 confirmations. At 2 s the short arm in pair 2 lost 228 and the reference arm in pair 4 lost 155. Five further confirmations were late in the 2 s reference arm in pair 6. All those deposits had matching SQL effects at audit. The negative excess values in some pairs reflect poor intact performance. They provide no evidence that stopping a replica helped. Some failures also lacked a gateway route record. The primary comparison preserves those outcomes.

No withdrawal-window deposit lacked a timely acknowledgment while having a matching deposit at audit. No duplicate deposits, incorrect acknowledgments or missing SQL results were observed. The audit cannot exclude later effects. The intact timeouts and route gaps preclude a deployment recommendation. This check neither establishes an application defect nor demonstrates a PBS advantage over direct observation.
