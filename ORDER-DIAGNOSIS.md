# Train Ticket order routing after pod removal

This is a post hoc investigation of a discrepancy in the [registered campaign](https://github.com/a-a-k/model-discovery-transfer/releases/tag/icse-rounds-46256390910-w15). It does not replace any model, change any published score, or add to the random-outage sample.

## What the stored observations establish

[Archived counts](order-archive.csv) cover the complete 25 series of 250 rounds in each of the two lowest outage levels. The analysis checks the sampling frame, draw sequence, and status counts and evaluates the archived graph on exactly those draws. A window contains 460 searches and 115 reservation requests. Availability means an HTTP status below 500 within the client window. HTTP success is insufficient evidence of a committed reservation.

* With one order replica and five simultaneous stops, the graph permitted reservation in 945 windows. In 148 of them the other order service was stopped. None of 17,020 reservation requests were HTTP-available there.
* With three order replicas and six stops the corresponding counts were 848, 138 and zero of 15,870. The [booking code](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-preserve-service/src/main/java/preserve/service/PreserveServiceImpl.java#L48-L57) invokes a [security check](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-security-service/src/main/java/security/service/SecurityServiceImpl.java#L107-L115) that requires both order services. Discovery found this edge, but the [registered target list](study/telemetry.py#L12-L15) omitted ts-order-other-service. This omission accounts for 0.4416 percentage points of the 7.942 point gap in the three-replica comparison on identical draws.
* For search in that same condition, the graph permitted 1,612 windows. HTTP availability was 92.36% in the 980 with all order replicas present, 31.04% in the 562 missing one and 30.46% in the 70 missing two. The latter two groups contribute 5.584 points to the total gap. This is a partition of observed error. The other simultaneously stopped services vary. The archive does not identify network destinations.
* With exactly one replica lost and the search path intact, all 460 searches timed out in 258 windows. In 256 of these, Kubernetes reported every surviving pod ready at both boundaries. Readiness between the boundaries is unknown.

The signed gap column is (predicted HTTP count minus observed HTTP count) divided by 3,593,750 attempts and multiplied by 100. Sum only within one replica configuration. This uses the graph evaluated on observed draws, so it differs from the separate Monte Carlo estimate. The archive stores counts, not the original request paths for every round.

## Independent diagnostic deployments

[GitHub Actions run](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49107330992) uses the same full deployment, three order replicas, the same load and two-second HTTP deadline. It checks the exact six-pod outage from the earlier ingress probe, only its order pod, only the other order service and no outage. Four fresh deployments per condition and delay give repeated mechanism checks. This small diagnostic sample is not intended to estimate the incident frequency.

Each deployment has a healthy window and retains the intervention for two more windows. The first starts immediately after pod disappearance or after 65 seconds on separate deployments. A late window starts at 125 seconds to check recovery without putting pods back. The positive delays allow more than two and four nominal 30-second refresh periods respectively. The [seat service](https://github.com/FudanSELab/train-ticket/blob/fa8d9efb35b2ed5ec1d18f60510167767c8fb2bf/ts-seat-service/src/main/java/seat/SeatApplication.java#L30-L34) uses a load-balanced client. The [Nacos starter](https://github.com/alibaba/spring-cloud-alibaba/blob/2.2.7.RELEASE/spring-cloud-alibaba-starters/spring-cloud-starter-alibaba-nacos-discovery/pom.xml#L77-L80) depends on Ribbon. [Spring Cloud](https://github.com/spring-cloud/spring-cloud-netflix/blob/v2.2.9.RELEASE/spring-cloud-netflix-ribbon/src/main/java/org/springframework/cloud/netflix/ribbon/RibbonClientConfiguration.java#L147-L149) uses a [periodic updater](https://github.com/Netflix/ribbon/blob/v2.3.0/ribbon-loadbalancer/src/main/java/com/netflix/loadbalancer/PollingServerListUpdater.java#L23-L24). Its default is a timing reference, not a direct measurement of each client's cache.

We collect registry membership, client status and response predicate, and TCP opening attempts to the order pods. Connections are deduplicated by endpoint tuple over the capture. The main connection counters use full seconds inside each window. Separate columns show the second straddling the start because those connection times are rounded down. A connection may carry many calls and a request may involve several connections. Missing SYN-ACK alone cannot establish the fate of a specific request. The diagnostic distinguishes calls to a removed address despite a current registry from continued registry advertisement. A delayed recovery alone cannot distinguish these mechanisms.

## Reproduction

Run live deployments only in GitHub Actions. To inspect archived evidence after downloading the files, use the following commands with Python, PyYAML and requests. The two original graph artifacts must be available under the indicated run.

```sh
gh release download icse-rounds-46256390910-w15 -p state.json.gz -p SHA256SUMS
grep '  state.json.gz$' SHA256SUMS | sha256sum -c -
gh run download 46253238914 -p 'raw-1-train-ticket-*-model' -D graphs
python -m study.order_archive state.json.gz graphs order-archive.csv
python -m zipfile -e order-receipts.zip receipts
python -m study.order_report receipts order-windows.csv
python -m unittest discover -s tests -p 'test_order_diagnostic.py'
```

## Observed results

[Per-window records](order-windows.csv) and [32 original diagnostic receipts](order-receipts.zip) accompany this report. Every cell below gives search acknowledgments out of 1,840 and reservation acknowledgments out of 460 across four deployments. Acknowledgment requires a successful response with the expected payload within two seconds. The load generator did not check durable database effects here.

| Intervention | First load delay | Healthy | First load | Same deployment at 125 s |
|---|---:|---:|---:|---:|
| One of three order pods | 0 s | 1840 / 460 | 0 / 2 | 1834 / 452 |
| One of three order pods | 65 s | 1840 / 460 | 1839 / 460 | 1840 / 460 |
| Same six stops as the ingress check | 0 s | 1840 / 460 | 0 / 1 | 1815 / 432 |
| Same six stops as the ingress check | 65 s | 1840 / 460 | 1840 / 460 | 1840 / 460 |
| Other order service only | 0 s | 1840 / 460 | 1840 / 0 | 1840 / 0 |
| Other order service only | 65 s | 1840 / 460 | 1840 / 0 | 1840 / 0 |
| No intervention | 0 s | 1840 / 460 | 1840 / 460 | 1840 / 460 |
| No intervention | 65 s | 1840 / 460 | 1840 / 460 | 1840 / 460 |

In all four one-pod immediate tests, the registry already showed the two surviving order pods at the last sample before the opening second and in all 124 in-window samples. Clients still initiated 20 distinct TCP opens to the removed address during full seconds, with no SYN-ACK observed. The four six-stop tests showed the same pattern in all 123 in-window registry samples and 21 opens. New opens from the seat service to that address were observed in the opening second or subsequent full seconds in each of these eight tests. One travel pod was unready at the end of a six-stop window. No such readiness loss was observed in the one-pod tests.

No attempts to reach the removed order pod were observed during full seconds of delayed or late windows. The transient failure is reproducible with only one order pod removed. The surviving pair can serve this workload once routing has settled. The static graph permits a path immediately, while the clients can still use a stale destination. The evidence does not identify the exact cache implementation, map every timeout to a single connection, or measure the instant of recovery. The two delays are observation times. Test traffic during the transition can itself change later outcomes.

The separate other-order intervention consistently prevented reservations even in the late window. This agrees with the required synchronous security check. A static model that omits that requirement can overpredict reservation availability even after routing settles. Keep both findings separate when interpreting the historical error. The historical series lacks per-window destination evidence, so the fraction caused by stale routing cannot be recovered from that series alone.
