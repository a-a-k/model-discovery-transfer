# Model discovery and graph simulation

[![Offline checks](https://github.com/a-a-k/model-discovery-transfer/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/a-a-k/model-discovery-transfer/actions/workflows/verify.yml) · [Release](https://github.com/a-a-k/model-discovery-transfer/releases/latest) · [Citation](CITATION.cff) · [License](LICENSE)

Reproduce the comparison between service dependency graphs and HTTP outcomes in Apache Fineract and Train Ticket. The repository includes the original forecasts, outage assignments, measured outcomes, and Python checks. The offline checks run without a cluster, a network connection, or a new fault injection.

## Quick start

Extract the [versioned archive](https://github.com/a-a-k/model-discovery-transfer/releases/tag/v1.0.0) or clone the repository. Run the following from the repository root with Python 3.11 or later and assertions enabled. The reference runtime is CPython 3.13.

```sh
python verify.py
```

The command checks the sizes and SHA-256 digests of five release assets, then runs five verification scripts. Use `python verify.py --verbose` for the numerical results. Only the Python standard library is required.

## Data and checks

| Question | Inputs and results | Command |
|---|---|---|
| Which instances stopped in each window? | [Outage masks](analysis/windows.csv.gz) · [Series](analysis/series.csv) | `python analysis/check.py` |
| How do structural predictions compare with measured outcomes on the same sets? | [Models](analysis/models.json) · [Conditions](analysis/conditions.csv) · [Strata](analysis/strata.csv) | `python analysis/replay_audit.py` |
| How does search availability vary with the number of surviving Order instances? | [Search comparison](analysis/search_interval.py) | `python analysis/search_interval.py` |
| What happened during replica withdrawal? | [Fineract probes](results/bank-probe/) · [Train Ticket client settings](results/booking-repeat/) | `python analysis/withdrawal_audit.py` |
| Does booking require Order Other? | [Assignments](protocol/order-other.json) · [Deployment observations](results/order-other/observations/) · [Summary](results/order-other/) | `python analysis/followup_check.py` |

## Campaigns

| System | Operations | Conditions | Series | Outage windows |
|---|---|---:|---:|---:|
| Apache Fineract 1.16.1 | Balance inquiry and deposit | 8 | 200 | 50,000 |
| Train Ticket v1.0.0 | Trip search and booking | 10 | 250 | 62,500 |

Each series contains 250 windows. Each window covers two operations, giving 225,000 operation-level observations. The experiment varies the number of replicas and the number of stopped instances. A successful HTTP attempt returns status 100–499 without a timeout or transport failure. The separate withdrawal tests also check timely confirmation and database effects.

The [analysis guide](analysis/README.md) describes the units, replay calculations, and source files. The [study lock](study-lock.json) identifies the applications and versions of Procrustes, Bering, and Sheaft. The [implementation](study/) and [deployment scripts](scripts/) support the live GitHub Actions workflows.

### Separate withdrawal experiments

- **Fineract.** [Gateway health checks](protocol/bank-probe.md) and [paired outcomes](results/bank-probe/pairs.csv).
- **Train Ticket.** [Initial diagnosis](protocol/booking-investigation.md), [first paired series](protocol/booking-replication.md), [complete repeat](protocol/booking-repeat.md), [client-specific timeouts](protocol/booking-factor.md), and [address refresh](protocol/booking-refresh.md).
- **Order Other.** [Protocol](protocol/order-other.md) and [results](results/order-other/) for six randomized pairs and eight additional outage sets. The new rule adds one required target. The original forecasts are preserved.

These experiments have distinct cohorts, timing, and outcome definitions. The [earlier five-application measurements](results/five-systems/) and [capacity study](protocol/capacity.md) are separate from the repeated-outage campaigns.

## Rebuild from checkpoints

```sh
python analysis/analyse.py
python analysis/compare.py
```

This writes the reconstructed tables to `.run/recalculated/` and leaves the archived data unchanged. The compressed inputs expand in memory. See [source assets and checksums](analysis/release-inputs.csv) for the original downloads.

## Live experiments

The [repeated-outage workflow](.github/workflows/icse-rounds.yml) uses GitHub-hosted runners and a previously completed [forecast workflow](.github/workflows/icse-replication.yml). The [Order Other workflow](.github/workflows/order-other.yml) records the separate intervention and sampling procedure. Live jobs provision isolated deployments, generate synthetic customers, and intentionally interrupt services. Use the offline checks to inspect existing observations.

## Citation and licensing

Use [CITATION.cff](CITATION.cff) to cite the software version. Original code is distributed under the [MIT license](LICENSE). External applications and dependencies retain their own licenses.
