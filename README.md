# Transfer of trace-based model discovery and graph simulation

Can a model built from healthy observations forecast how many additional business operations will fail when a deployment goes from two ready replicas to one? This repository tests the published Procrustes, Bering and Sheaft pipeline on Apache Fineract and Train Ticket. A zero-change forecast, an explicit routing calculation where its assumptions apply, and a separately trained direct load test answer the same question. Predictions are saved before the independent validation runners start.

| Subject | Operations in the offered stream | Intervention | Runtime |
|---|---|---|---|
| Apache Fineract 1.16.1 | Read a savings account (80%), deposit and reconcile the balance (20%) | Stop and restore one API instance | Docker Compose, HAProxy, Tomcat, PostgreSQL |
| Train Ticket v1.0.0 | Search for a known train (80%), reserve and reconcile an unpaid order (20%) | Scale the order service from two to one and back | Single-node k3s, released services, Nacos, RabbitMQ, MySQL |

The external outcome is the increase in incorrect operations per 1,000 offered at the same workload. Write success requires both a correct response by the deadline and exactly one independently verified effect. A held-out test measures the change. A separate short database interruption checks that the tests can detect a broken business operation.

## Fineract bulk payout workload

Can the bank take one of its two Fineract API replicas out of service while posting a morning payout? Bulk disbursement is a documented Mifos Payment Hub use case, with Fineract available as its account management system. The experiment represents the account-posting step. Each payment instruction becomes one deposit through the Fineract Savings API to a distinct recipient account. [Mifos bulk payments](https://payments.mifos.org/)

**Source of the batch size.** The Deutsche Bundesbank’s November 2026 SEPA-Clearer rules allow up to 100,000 credit transfers in one logical `pacs.008` bulk. We select a full bulk as a stress case. This limit gives the size of a payment batch. The arrival times, posting deadline and read traffic below are study assumptions. [Bundesbank rules, table 11, page 32](https://www.bundesbank.de/resource/blob/626668/e7d95eec82f60e5410638edd892bf81c/472B63F073F071307366337C94F8C870/2026-11-15-verfahrensregeln-sepa-ueberweisungen-data.pdf#page=32)

**Offered workload.** The bank wants the funds posted by 09:00. A file arriving at 08:00 leaves one hour. A half-hour delay halves the available posting time. The study specifies the same mix of 80% balance reads and 20% deposits in both conditions. Each full window therefore offers 100,000 deposits plus a background stream of 400,000 reads. [Study protocol](PROTOCOL.md)

| Payout file arrives | Time to 09:00 | Required deposits/s | Offered balance reads/s | Total business operations/s |
|---|---:|---:|---:|---:|
| 08:00 | 3,600 s | 27.78 | 111.11 | **138.89** |
| 08:30 | 1,800 s | 55.56 | 222.22 | **277.78** |

The exact offered rate is `500,000 / window_seconds`. **139 and 278** are rounded labels for synthetic Fineract profiles awaiting qualification. The earlier two-replica series tested 1.2 and 3 operations/s. [Earlier measurements](https://github.com/a-a-k/model-discovery-transfer/releases/tag/study-46129524542-1)

**Qualification and comparison.** The healthy check asks whether the generator sustains the offered rate on GitHub Actions and whether two ready replicas complete at least 99% of each operation type correctly within two seconds. A short check measures its own interval. Establishing how many recipients were paid by 09:00 requires the full window and a record of which accounts had exactly one correct credit at the cutoff. Later database reconciliation establishes the eventual outcome.

### What a comparison would have to establish

The objective is the same accuracy on a useful external forecast at lower total effort, or better accuracy at comparable effort. A paired study would save every forecast before independent trials with two ready replicas and with one withdrawn at the same rate. The outcome is the additional incorrect or late operations per 1,000 offered, separately for each operation type.

The earlier Fineract model contained one service and no edges. Tracing witnessed a PostgreSQL call. In that model, the exact graph calculation gives the same probability as Sheaft for a withdrawal. Both predict zero extra losses when the supplied replica availability equals one, even if queues make clients miss their deadlines. Train Ticket produced no PBS forecasts in the earlier series. Its workload and operation graphs need independent justification. [Fineract model artifact](https://github.com/a-a-k/model-discovery-transfer/actions/runs/46129524542/artifacts/15257471480) · [Published results](https://github.com/a-a-k/model-discovery-transfer/releases/tag/study-46129524542-1) · [Sheaft assumptions](https://github.com/MB3R-Lab/Sheaft/blob/9248f50ccb1bc93dc26f1ca234b4f88b52880031/docs/assumptions-and-limitations.md)

**Candidate extension under review.** A possible gain is to reduce the cost of finding which resource limits a business operation. For Fineract, a queue at each API replica and a queue at the shared database can give similar healthy response times but different predictions after withdrawal. A candidate would use the observed call paths and resource measurements to choose an additional diagnostic only when the explanations imply materially different client outcomes. The new work would be selecting and reusing those measurements. A per-operation tolerance, measurement costs and a stopping rule would have to be specified before trials.

For example, equal routing at the lower rate sends 69.44 operations/s to each API. At the higher rate, a 1:3 split sends 69.44 to one API and 208.33 to the other. Swapping the two destinations and comparing with equal routing at the higher rate gives a diagnostic at the agreed workloads, with both replicas running. Check the actual rates and read/write mix per replica, database activity, connection waits and contention on the shared runner. The high-rate, single-replica case reaches 277.78 operations/s and remains outside the per-replica range of this diagnostic.

Any evaluation of this extension must give the controls access to the same graph, operation semantics, counters and diagnostic runs. Compare with a zero-change forecast, exact graph evaluation, a small API/database queue model (including direct event simulation on the same inputs), and short paired withdrawal tests with early stopping. Each control can reuse its probes across operations and profiles. Compare errors at equal forecast coverage on the same held-out trials. Count preparation, instrumentation including optional eBPF, failed attempts and measurement in both engineer time and aggregate runner minutes. If an inexpensive control can select the same probe and issue the same forecast at the same cost, the practical advantage criterion is unmet. The extension is a design proposal awaiting a scope decision. [Original comparison protocol](protocol/capacity.md)

## Reproduce the earlier series on GitHub

1. Use a public fork with GitHub Actions enabled and open **Actions → Runtime qualification**. Select the application and footprint. For Train Ticket, first check the full release. Record its runner limits and the reason before using the operation-complete slice.
2. In **Actions → Transfer experiment**, select **pilot**, the qualified footprint and one seed. The pilot tests the entire chain, including frozen forecasts, the live comparator and scoring.
3. Use **confirm** and 12 independent seeds to reproduce the registered main series. The workflow accepts 8–24 for subsequent studies. Each subject acquires one fixed portfolio of forecasts, reused by all held-out seeds. Systems and seeds run in parallel, with a separate validation runner for each offered load. The direct comparator can stop after 4 or 8 independent probes and has a ceiling of 24 per load. Its pilot uses one probe. Failed or missing cases appear in the report.
4. Each run publishes a versioned prerelease with the table, per-seed CSV, summary, Actions cost ledger and compressed public evidence. The term *confirm* identifies the registered series. Check coverage, uncertainty and evidence before drawing a conclusion.

See [the protocol](PROTOCOL.md), [pinned subjects and tool versions](study-lock.json), [Actions runs](https://github.com/a-a-k/model-discovery-transfer/actions) and [published evidence](https://github.com/a-a-k/model-discovery-transfer/releases). Local verification consists solely of synthetic tests with `python -m unittest discover -s tests`. Install requests and PyYAML for those tests. Research workloads run only in GitHub Actions.
