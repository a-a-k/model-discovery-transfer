# Client routing diagnosis · 14 December 2026

The investigator and independent skeptic agree on NO-GO for a new research PoC or mass experiment on the present evidence. The original criterion remains better external accuracy at comparable total cost, or equivalent useful accuracy at lower total cost. Under monotone address removal with fatal stale calls the joint distribution of the client update times evaluated at the first contacts gives the same answer as cached direct evaluation. Even correlated phases and the HAProxy check duration do not break this equivalence. Both methods would need the same semantic information, preparation, measurements and allowance for early stopping. No new model, method comparison or claim of practical benefit is authorized by this diagnostic.

## Diagnostic question

Which actual clients keep selecting the withdrawn Order address, and when? Is an in-flight connection still pending after fresh attempts cease? Can a clean control be retained without the eBPF collector?

One GitHub Actions deployment per combination of the original and requested two-second refresh settings for Seat and for Security plus Preserve. These are the shared and booking-specific callers identified in the healthy traces. The process-wide Ribbon option affects more than the Order endpoint. Log membership for Order separately per caller. Keep the two control and withdrawal workloads, application deadline, slot assignment and continuous injection unchanged from the previous recheck. No eBPF agent. Record caller connection attempts using only SYN headers of the three clients to the three Order instances on this disposable local cluster. Count retries of the TCP handshake separately from first attempts. These are transport events, not HTTP calls. Reused connections produce no new handshake. No attribution of individual Seat connections to search versus reservation based solely on timing.

Primary diagnostic outputs are control and withdrawal losses by operation, registration of the selected address, client list changes, new connection attempts and retransmissions, and the SQL result for timed-out reservations. Use the withdrawal command as time zero. Preserve missing observations. Compare the full 29 seconds and the first two seconds separately. One draw per configuration cannot establish the population effect of the timer. Timeouts already observed in earlier runs are development data. No post-hoc prediction will be scored as prospective.

## Which assumptions need correction?

### Fineract

The earlier forecast bounds address lifetime by one health-check interval. The [HAProxy 3.0 manual for timeout check](https://docs.haproxy.org/3.0/configuration.html#4-timeout%20check) says an unset check timeout gives the full check the interval as its timeout budget. The [deployment](../deploy/fineract/haproxy.cfg) omits this option and uses fall 1, so a single failed probe removes the instance when the check **finishes**. The configured interval determines neither the exact time of the next probe nor the time at which it finishes.

Measure from the command. Write E for loss of service, R for the residual time from loss to the next check start, and C for the duration of that failed check. For the observed one-failure removal path with no earlier in-flight check, removal is at E + R + C. Distinguish a refused connection, where C can be short, from an unanswered connection, where C can consume the interval. If the failed check starts before service loss or membership changes independently, that decomposition needs its own event path.

In the [two archived deployments](../results/five-diagnostics/bank.csv) both first DOWN samples contain L4TOUT. The checks took 999 ms and 2,001 ms. The start of the failing check can only be estimated retrospectively. Under a uniform residual phase and a full timeout, a one-second interval would imply mean exposure after service loss of 1.5 s instead of 0.5 s. A two-second interval would give 3 s instead of 1 s. These conditional expectations explain the direction of the discrepancy. They are not held-out predictions. The failure mode and distribution of the phase would need independent support. A direct calculation can incorporate the same term at negligible cost.

### Train Ticket

[Travel](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-travel-service/src/main/java/travel/service/TravelServiceImpl.java#L421-L433) asks Seat about two classes of tickets per trip. [Seat](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-seat-service/src/main/java/seat/service/SeatServiceImpl.java#L138-L152) queries the sold tickets for the relevant trains from Order. [Reservation](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-preserve-service/src/main/java/preserve/service/PreserveServiceImpl.java#L47-L57) first calls Security, whose [order query](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-security-service/src/main/java/security/service/SecurityServiceImpl.java#L108-L141) runs before seat assignment. Preserve also [submits the order](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-preserve-service/src/main/java/preserve/service/PreserveServiceImpl.java#L392-L403). These are different callers of a shared service. Their routing state, refresh schedules and pending connections can differ. The search predicate tests for the requested trip in a timely response and does not validate every returned seat count.

## Results and interpretation

[Deployment jobs](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49223342548) · [Aggregation](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49227663364) · [Reproduction and post-refresh audit](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49227923295)

All observations below are diagnostic. Each row is a separate deployment and a single removal. Regular means approximately 30 seconds, short means approximately 2 seconds. The intervals are supported by the median gaps between the actual list reads in all twelve client logs. Security and Preserve were changed together. Every cell started with three registered Order instances. All callers retained their pod identities. The same logical slot was removed. Physical identities differ between deployments.

The entries are failed or late operations / attempts. Each window lasts 29 seconds and the fault window starts at the scale command. The previously used two-second client deadline and the 99% control objective for each operation are unchanged. Both control columns must be inspected before interpreting a row.

|Seat|Security and Preserve|Control search|Control reservation|Search after command|Reservation after command|
|---|---|---:|---:|---:|---:|
|30 s|30 s|13/460|17/115|250/460|115/115|
|30 s|2 s|0/460|0/115|3/460|2/115|
|2 s|30 s|0/460|0/115|3/460|109/115|
|2 s|2 s|0/460|0/115|3/460|4/115|

The 30 s / 30 s row misses both control objectives. Preserve it for transparency and exclude it from causal interpretation. On the three clean controls, search lost three attempts every time. Changing Seat alone was insufficient to protect reservations in the observed deployment. The two rows with short booking-client intervals merit replication. A single draw per cell cannot separate the client setting from timing, host effects or interactions.

### What happened after membership changed?

For each deployment, take the latest among the three first log entries that showed exactly the two surviving Order addresses. Count only operations **started** from that instant to the end of the fault window. This secondary diagnostic rules out interpreting a late completion of an earlier client request as a new operation. It does not measure the internal application time of the address list.

|Seat|Security and Preserve|Latest first exclusion from command|Search losses after that instant|Reservation losses after that instant|
|---|---|---:|---:|---:|
|30 s|30 s (weak controls)|27.934 s|18/18|3/3|
|30 s|2 s|18.296 s|0/165|0/47|
|2 s|30 s|7.619 s|0/342|81/81|
|2 s|2 s|2.692 s|0/414|0/107|

For the 2 s / 30 s case every one of those 81 reservations timed out. There were no observed first SYNs to the withdrawn address from the three callers after each one's first list without it. Earlier attempts still produced SYN retransmissions up to 39.16 s from the command, during the observation period including reconciliation. In the 2 s / 2 s case retransmissions continued up to 38.08 s, yet the last 107 reservations all succeeded. Retransmission duration alone cannot explain the observed service loss. The counts do not prove blocking in a specific pool or queue.

For the 30 s / 2 s case the last observed first SYN from Seat to the withdrawn address was at 0.433 s. The first Seat list without it was logged at 18.296 s. A list entry therefore cannot be converted directly into a mandatory new connection. The [healthy routes](../results/order-clients/healthy-routes.csv) show six Seat contacts in each of the 430 complete searches and coverage of all three instances in 420 searches. Those traces cannot be replayed as six independent, invariably fatal address choices after withdrawal. TCP connection reuse, retries and application response semantics require separate evidence. Two of 107 complete healthy reservation sequences also disagree with the expected order of clients. Do not impose an exact schedule from timestamps alone.

### Reservation effect

For 2 s / 30 s, 108 of the 109 failed reservations timed out. The delayed SQL audit found one matching order for 11 of these 108 and no matching effect for 97. These are aggregate results across the full fault window. The exported counts do not assign SQL effects to the 81 later starts. No matching effect at the audit horizon does not establish that a write can never complete.

### Decision

The investigator and skeptic retain NO-GO on a large series and the original superiority claim. The operational corrections required of future modeling are to separate registry membership, client selection, connections still in progress and the client's deadline from the committed effect. The existing M3 estimates are unchanged. No new simulator or fitted per-client probabilities were derived from these four outcomes. A direct state machine using the same state, caching and stopping can reproduce identical transitions. Neither accuracy nor cost superiority over it follows from these measurements.

The unresolved mechanism is why later reservations stall on one deployment while search continues. A targeted check would need time-aligned client pool occupancy, time waiting to acquire a connection and request progress at Security and Preserve, with the same semantics available to direct evaluation. Application payloads and personal data are unnecessary for these measurements.

[All operation counts](../results/order-clients/operations.csv) · [Client events](../results/order-clients/clients.csv) · [Per-second counts](../results/order-clients/seconds.csv) · [Checksums](../results/order-clients/SHA256SUMS)
