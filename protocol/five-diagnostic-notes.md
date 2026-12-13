# Diagnostics of the matched withdrawals

These checks explain failures in the [first measurements](../results/five-systems/README.md). They leave the forecasts, denominators and original practical criterion unchanged. The evidence comes from fresh GitHub Actions runners, one deployment per requested setting for each system. It is exploratory evidence. It provides no independent estimate of the distribution of switching times.

## Fineract

[Jobs](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49152450227) · [Implementation](../study/five_bank_check.py) · [Gateway table](../results/five-diagnostics/bank.csv)

Each runner received 4,000 reads and 1,000 deposits in 36 seconds with three API replicas, then an identical sequence of operation types during withdrawal of the same assigned replica. The client deadline remained two seconds. Both controls were clean. The gateway logged each selected backend and connection timing under a synthetic request key. The export discards the keys and all request contents. Some successful requests have no matching log entry. Every failed request had a matching entry.

Time starts at the command. The runner sampled the isolated HAProxy status endpoint at about 50 ms intervals. The lower and upper bounds use the start of the last UP poll and the end of the first DOWN poll. The failed check duration comes from that first DOWN record.

|Configured interval|Container exit|HAProxy DOWN|Check result|Failed check duration|Failed reads|Failed deposits|
|---|---:|---:|---|---:|---:|---:|
|1 s|84 ms|1,540–1,593 ms|L4TOUT|999 ms|63 / 4,000|8 / 1,000|
|2 s|77 ms|2,462–2,515 ms|L4TOUT|2,001 ms|100 / 4,000|13 / 1,000|

The observed failure was a connection timeout during the check. The start of that check is estimated at about 0.54–0.59 s and 0.46–0.51 s respectively, by subtracting its duration from the observed DOWN bounds. The gateway still routed traffic to the withdrawing backend while the check was pending. All 71 and 113 unsuccessful attempts selected that backend. No failed attempts started after the upper bound. Even measuring from recorded container exit, 22 and 18 failures started more than a configured interval later.

The forecast used an address removal delay bounded by one interval. It omitted the duration of an unsuccessful probe. A single failed check sufficed to remove a replica, but the gateway first had to wait for the check result. A future comparison should give exactly the same timeout and phase information to both algorithms. These two observed durations cannot be used as advance inputs on the same deployments.

All 8 and 13 unsuccessful deposits timed out. The SQL audit at least 20 seconds after the block found no matching deposit effect for those attempts. This check is limited to the audit horizon. A timeout alone does not establish that a write failed.

## Train Ticket

[Jobs](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49152314942) · [Implementation](../study/five_rail_check.py) · [Healthy operation table](../results/five-diagnostics/rail.csv) · [Discovery log intervals](../results/five-diagnostics/refresh.csv)

No Order replica is withdrawn. Each runner retains three instances. Both use the existing segment workload of 460 searches and 115 reservations over 29 seconds, with a two-second client deadline. After two warm-up blocks, run three blocks with the same operation ordering and distinct fixtures. The first precedes eBPF instrumentation, the second includes it, and the third follows shutdown of the tracing agent. The collector remains running after the agent exits. Order effects, travel dates and host differences remain possible confounders. Host CPU pressure measures time with runnable tasks waiting for CPU. It is distinct from CPU utilization.

Both settings enable the same narrow debug logger on Seat, Security and Preserve. The requested two-second property applies to the clients within each of these processes. The table measures gaps between discovery log entries for Order on each client. These are evidence of list reads on a healthy system. They cannot establish the moment at which a stale address or an existing connection disappears after a real withdrawal. No missing log or span is treated as a zero interval.

### Observed healthy outcomes

All blocks started and completed 575 attempts. Nacos reported three Order instances after every block. The application pod IDs at the beginning and end matched. Cumulative container restart counts were nonzero and their timing is unresolved.

|Setting|Operation|Before losses|With eBPF losses|After losses|Median response time before / with / after, ms|
|---|---|---:|---:|---:|---:|
|Regular|Search|0/460|220/460|0/460|99 / 1,958 / 96|
|Regular|Reservation|0/115|80/115|0/115|151 / 2,002 / 134|
|2 s|Search|0/460|0/460|0/460|80 / 482 / 84|
|2 s|Reservation|0/115|0/115|1/115|118 / 628 / 119|

On the regular runner, 299 of the 300 losses with tracing were timeouts. CPU pressure increased from 53.7% to 94.5% and returned to 50.1%. On the other runner the corresponding values were 39.3%, 91.1% and 41.3%. The 2 s setting alone is insufficient to explain the previous failures. These are two separate deployments and a fixed order of instrumentation. This evidence identifies a measurement disturbance worth removing. It does not isolate a universal eBPF cost or establish that tracing caused every prior timeout.

The very first full warm-up lost 554/575 and 515/575 respectively, before eBPF was active. The second warm-up had zero losses on both runners. Startup state is another risk. The original failed controls occurred after two warm-up blocks, so the first warm-up alone cannot explain them.

Security and Preserve recorded median gaps near 30 s on the regular runner and 2 s on the changed runner. Seat emitted zero and one matching log entry respectively. The period for Seat remains unresolved. This is important for search, which calls Order from Seat.

### Repair and scope

The discovery runner still collects eBPF traces. The control and withdrawal runners no longer launch that collector. They already receive a sealed forecast and need only the external outcomes. The runner records whether each control meets the existing [99% within two seconds objective](../study/capacity.py). All observed controls remain available, including failures and unknown SQL results. This flag is a diagnostic added after the first series.

[Diagnostic report build](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49155287902) · [Separate verification using the unchanged forecasts](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49155455627)

## Separate continuous checks with the collector off

[Verified comparison](../results/five-recheck/recheck.csv) · [Score audit](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49158478845) · [Measurement fix](https://github.com/a-a-k/model-discovery-transfer/commit/7ba5c7a)

There is one new deployment per setting. The audit matched the archived forecast SHA-256, operation counts, assignment seed, selected logical slot and time origin. Physical instances and deployment state differ. The original checks remain in their own archive. The controls passed all 460 searches and 115 reservations on each deployment. The table covers 29 seconds from the withdrawal command. Predictions and observed percentages are incremental losses, with no change in the advance forecasts.

|Setting|Operation|Observed failures|Observed|M2 one contact|M3 all contacts|
|---|---|---:|---:|---:|---:|
|Regular|Search|3 / 460|0.65%|17.18%|51.10%|
|Regular|Reservation|107 / 115|93.04%|17.21%|43.60%|
|Requested 2 s|Search|3 / 460|0.65%|1.10%|3.25%|
|Requested 2 s|Reservation|1 / 115|0.87%|1.14%|2.74%|

On the regular deployment, 106 of 107 failed reservations exceeded the deadline. The last failed reservation began 28.95 s after the command. Under the requested 2 s setting all four failed attempts started in the first two seconds. A reservation timeout does not tell us whether the order was eventually persisted. Search success uses the registered trip-presence predicate. It does not check every response field.

M3 was closer than M2 only for reservations on the regular deployment. It overpredicted search loss by about 50 percentage points there. Counting all observed calls as fatal exposures and assuming a common refresh law for these clients remain unverified assumptions. The observed difference in reservation losses cannot be attributed to the timer alone from these two deployments. Further diagnosis should distinguish actual address use and mandatory calls on the search and reservation paths. A mass campaign and a practical superiority claim remain unsupported.
