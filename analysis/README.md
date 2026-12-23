# Offline analysis

Start with `python verify.py` at the repository root. Run the scripts with assertions enabled. No script in this directory starts an application or injects a fault.

## Random outages

Each row of [windows.csv.gz](windows.csv.gz) describes one outage. Sort the instance labels in the corresponding [model](models.json) lexicographically. Bit zero of the hexadecimal mask refers to the first label. A set bit means that the instance was stopped. The graph for each operation specifies an entry and the targets required for structural availability.

[conditions.csv](conditions.csv) groups observations by system, replica count `r`, stopped instance count `k`, and operation. The `mix` rows combine four reads or searches per write. Keep individual operations separate when diagnosing an error.

| Column | Meaning |
|---|---|
| `forecast` | Recorded simulation estimate for the specified failure distribution |
| `mask_mean` | Mean structural prediction evaluated on the actual failure sets |
| `live` | Mean observed HTTP success fraction |
| `composition` | Forecast minus structural replay mean |
| `within` | Structural replay mean minus live mean |
| `gap` | Forecast minus live mean |

The values are fractions. Multiply differences by 100 for percentage points. [series.csv](series.csv) retains the individual series. [strata.csv](strata.csv) separates the structural decision and the number of stopped application replicas. [sensitivity.csv](sensitivity.csv) records the sensitivity checks.

## Withdrawal tests

For a deployment, excess loss is the loss count in the withdrawal cohort minus the intact count. Each paired reduction compares excess losses between settings. SQL checks count matching orders at least 20 and 150 seconds after traffic ends. These checks do not establish exact commit times.

The [complete repeat](../results/booking-repeat/) and the [incomplete series](../results/booking-replication/) are separate. Use only complete pairs and the fault rows for the database comparison. The after-exclusion rows are nested subsets. The timing groups have separate denominators.

## Dependency validation

[followup_check.py](followup_check.py) reconstructs assignments from the archived masks and [two additional model-source sets](../results/order-other/source-sets.json). It checks the predictions by direct service presence, recomputes the database comparison with each pair omitted, and runs the [deployment checks](../study/order_other_report.py). The root verifier also compares the two source sets with the original Train Ticket forecast file.

The eight six-instance draws come from sets where the booking rules disagree. For an observed HTTP booking fraction y, the reduction in absolute error is 1 − 2y on these sets and zero elsewhere. The uniform population weight is 376,326 / 18,003,208. See [Order Other results](../results/order-other/) for the interpretation and uncertainty.

## Provenance

The [asset manifest](release-inputs.csv) identifies each original GitHub release by tag, file name, byte count, SHA-256 and URL. The files in [inputs](inputs/) include forecasts for each application, Fineract wave 48, Train Ticket wave 43, and the Train Ticket audit. [audit.json](audit.json) records the run identifiers, source revisions and interruptions.

From the repository root, run `python analysis/analyse.py` to reconstruct the summary tables and provenance. The default output directory is `.run/recalculated/`. Run `python analysis/compare.py` to compare all four tables and the audit file. The program reads one system at a time. Line endings and the least significant floating-point digits can vary by platform.
