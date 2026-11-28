# Transfer of trace-based model discovery and graph simulation

Can a model built from healthy observations forecast how many additional business operations will fail when a deployment goes from two ready replicas to one? This repository tests the published Procrustes, Bering and Sheaft pipeline on Apache Fineract and Train Ticket. A zero-change forecast, an explicit routing calculation where its assumptions apply, and a separately trained direct load test answer the same question. Predictions are saved before the independent validation runners start.

| Subject | Operations in the offered stream | Intervention | Runtime |
|---|---|---|---|
| Apache Fineract 1.16.1 | Read a savings account (80%), deposit and reconcile the balance (20%) | Stop and restore one API instance | Docker Compose, HAProxy, Tomcat, PostgreSQL |
| Train Ticket v1.0.0 | Search for a known train (80%), reserve and reconcile an unpaid order (20%) | Scale the order service from two to one and back | Single-node k3s, released services, Nacos, RabbitMQ, MySQL |

The external outcome is the increase in incorrect operations per 1,000 offered at the same workload. Write success requires both a correct response by the deadline and exactly one independently verified effect. A held-out test measures the change. A separate short database interruption checks that the tests can detect a broken business operation.

## Reproduce on GitHub

1. Use a public fork with GitHub Actions enabled and open **Actions → Runtime qualification**. Select the application and footprint. For Train Ticket, first check the full release. Record its runner limits and the reason before using the operation-complete slice.
2. In **Actions → Transfer experiment**, select **pilot**, the qualified footprint and one seed. The pilot tests the entire chain, including frozen forecasts, the live comparator and scoring.
3. Use **confirm** and 12 independent seeds to reproduce the registered main series. The workflow accepts 8–24 for subsequent studies. Each subject acquires one fixed portfolio of forecasts, reused by all held-out seeds. Systems and seeds run in parallel, with a separate validation runner for each offered load. The direct comparator can stop after 4 or 8 independent probes and has a ceiling of 24 per load. Its pilot uses one probe. Failed or missing cases appear in the report.
4. Each run publishes a versioned prerelease with the table, per-seed CSV, summary, Actions cost ledger and compressed public evidence. The term *confirm* identifies the registered series. Check coverage, uncertainty and evidence before drawing a conclusion.

See [the protocol](PROTOCOL.md), [pinned subjects and tool versions](study-lock.json), [Actions runs](https://github.com/a-a-k/model-discovery-transfer/actions) and [published evidence](https://github.com/a-a-k/model-discovery-transfer/releases). Local verification consists solely of synthetic tests with `python -m unittest discover -s tests`. Install requests and PyYAML for those tests. Research workloads run only in GitHub Actions.
