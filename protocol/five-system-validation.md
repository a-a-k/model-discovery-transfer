# Prospective withdrawal comparison

[Question, cost and independent review](five-system-decision.md) · [Healthy source jobs](five-sources.json) · [Forecast run](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49145502355)

Each configuration gets a fresh standard public Ubuntu runner. A job must verify the archived forecast checksum before bringing up the application. The first matrix measures ten deployments, one paired block per configuration. Its purpose is to check the intervention, alignment and external predictions before repetition. One deployment supplies one draw. Requests within it are dependent. These measurements cannot estimate between-deployment uncertainty or replace the previous random-outage series.

| System | Target | Replicas before → after | Offered per block | Configured or assumed base interval |
|---|---|---|---|---|
| DeathStarBench Social Network | User Timeline | 2 → 1 | 240 in 60 s | 500 ms |
| OpenTelemetry Demo | Product Catalog | 2 → 1 | 240 in 60 s | 500 ms |
| Spring Petclinic Microservices | Visits | 2 → 1 | 240 in 60 s | 500 ms |
| Apache Fineract | API | 3 → 2 | 4,000 reads + 1,000 deposits in 36 s | 1,000 ms |
| Train Ticket | Order | 3 → 2 | 460 searches + 115 reservations in 29 s | 30,000 ms assumed |

The first three use the previous V4 healthy workload for continuity. The new two use the synthetic payout hour and G822 segment defined in this repository. Rates describe a test workload. They do not establish production traffic. For the changed setting, use one business deadline (2 s) as the requested polling interval. Four deployments use HAProxy checks with fall 1. Train Ticket requests a Ribbon property on the three calling services. JVM options do not prove binding, client refresh, connection expiry or a causal effect of this property. Until the effective update is independently verified, treat these as nominal scenarios.

Predict the effect of a uniformly selected lost replica for arrivals uniformly distributed over the first 2 seconds and separately over the full block. Assume a shared time to address refresh uniform on [0, interval], a fatal stale mandatory contact and unchanged other components. Independent client phases are a sensitivity check. Reuse complete healthy contact sequences. Report unresolved traces and retain unjoined Train Ticket eBPF observations separately from client counts. Successful rerouting, retry, connection lifetime and backlog are outside this hypothesis.

* M0 checks the stock PBS structural projection, with the controlled target and the logical operation entry. This is a single-target projection, with other dependencies held up. It cannot measure full graph discovery quality.
* M1 holds observed replica selections fixed throughout the block.
* M2 retains the first target contact and allows refresh.
* M3 retains all contacts and allows refresh. Its common-phase estimate must equal cached direct earliest-contact integration. No accuracy gain over this exact comparator is possible under these assumptions.

For each setting run the same sequence of operation types first with all replicas and then after withdrawal. Use separate write identifiers. For Docker use the recorded exit time. For k3s use the first confirmed absence after scaling and record command-to-confirmation time separately. The pre-confirmation gap in Train Ticket is unobserved. Log the first generated request offset and exclude starts outside each window. Control always runs first, so warming, order and state changes remain possible confounders. At 4 operations/s there are only eight offers across operations in the early interval.

The primary outcome is the signed change in late or semantically failed operations per 1,000 attempts, by system, profile, operation and window. For Fineract and Train Ticket use timely, valid client response and report SQL verification separately. For Petclinic retain the previous visit persistence rule. Exclude no failed responses. Missing denominators stay missing. Report absolute errors for all eligible methods. Preserve controls without target calls, differences between settings and missing data separately. Forecast implementation uses single-target projection and an external route evaluator. No modification of a Sheaft release.

The ten jobs provide instrumentation and effect estimates for individual deployments. Positive claims require independent repetitions and the full comparison in the decision record. Keep both the measurement failures and retry costs. No tuning from these outcomes may be called an unseen validation on the same jobs.

## Continuous arrival measurement

Run a separate matrix with the same sealed predictions, loads and configurations. Keep it separate from the first ten deployment checks. The first matrix exposed a delay between exit and traffic and an empty early Petclinic write cell. For this second measurement the workload runs across the withdrawal command. No validation response enters the forecast. The first matrix already exposed some outcomes at both settings, so the new runs are fresh replications with an improved timing protocol.

Use two consecutive workload blocks with the same sequence of operation types. Trigger withdrawal asynchronously at the midpoint and measure the second block from command initiation. Docker exit time is also recorded. For Train Ticket the command scales Order from three copies to two. Check the actual lost identity and remaining inventory after traffic. Keep the k3s removal delay inside the exposure interval. Control starts before the command can still complete after it. A control start after the command or a second-block start before the command is outside the respective score. Reuse the prior equal mix on the three smaller workloads, permuting each complete set of operations to ensure representation within a deadline. Preserve the existing seeded 4:1 sequences on the other two. Retain the raw counts.
