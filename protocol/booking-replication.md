# Reproducibility of the Train Ticket connection timeout intervention

## Decision before new deployments

This is a separate engineering replication of the [original application check](booking-investigation.md), authorized after its results. Hypothesis: bounding connection establishment in Preserve and Security reduces the additional number of unconfirmed bookings during an Order withdrawal by reducing outstanding calls and downstream waits. The only application intervention remains the [two-second connect timeout](../repair/bound-connect.patch). No retries of bookings, refitting, simulator changes or new M3 predictions. The historical deployments are excluded from the replication.

Lead and independent skeptic both record GO for the application replication and NO-GO for the original claim of superior PBS accuracy at comparable cost or the same useful result at lower cost. A direct check for a surviving replica implies the same zero incremental loss as the structural projection M0. With identical service knowledge, control and withdrawal, HTTP, SQL, stacks and network data, direct monitoring can find these symptoms. A cost comparison would charge discovery or inventory, design, instrumentation, setup, all failed attempts, human diagnosis, remedy and verification, allowing the same early stopping. These runs measure the application intervention only. Workflow time is partial accounting.

## Protocol

Use the previous release, one fresh public GitHub Actions runner per deployment, fixed Order slot c out of three, same traffic, client refresh periods, two warmups, follow-up and instrumentation on both arms. For each target timing use six independent deployment pairs. A deterministic pseudorandom draw seeded by the assigned GitHub run ID, timing and pair number places the two arms in lanes a/b. Keep every assignment, never replace a weak control or stop on a favorable outcome. A missing deployment prevents confirmation in its phase.

A request that starts immediately before withdrawal may finish after it. In the previous early bounded deployment the two failing control bookings started 356 and 54 ms before the command. In the late stock deployment failures also started more than two seconds before the command. Preserve the old results. In the new stream separate these cohorts by predetermined index:

* 575 control arrivals over 29 s (460 searches, 115 bookings).
* 40 arrivals on another travel date (32 searches, 8 bookings). This is the smallest whole 4:1 mix covering a two-second deadline at 575/29 operations per second, about 2.017 s. Keep these outcomes separate, with no idle interval.
* Issue the withdrawal at the next arrival, then observe the same 575-operation sequence as control over 29 s with distinct customers and inventory. Check actual start times against the command, including every control start plus two seconds. Keep the two-second deadline, the ordinary SQL audit and another at least 150 s after traffic.

Retain the prior Security address removal targets at 5.424 s (early) and 24.189 s (late). Require its first logged exclusion within one operation deadline of its target and within one deadline between paired arms. Other clients refresh independently. Record all exclusion times, require stable identities, initial membership of three, observed exclusion without reappearance by all three callers, unchanged victim and full delivery. Comparison after the last exclusion is descriptive with its own denominator. A logged address change alone does not prove an individual socket used it.

## Decision rule

A useful booking has a valid response within two seconds plus exactly one matching SQL order at the final audit. Compare post-withdrawal lost bookings minus control losses in each deployment. A win requires a strictly smaller increase with the patch. Keep all assigned pairs per phase. Use the one-sided exact binomial upper tail with six pairs and null win probability 1/2, counting ties as non-wins. Two timings give a Bonferroni threshold of 0.025 per phase. Six is the smallest number allowing a positive result even with unanimous improvement (1/64, versus 1/32 for five). This is a low-power reproducibility check. Individual requests are not independent replications.

For a strict result in a phase also require both controls in every pair to meet 99% separately for search and audited booking, valid timing and deployment checks, and no duplicate, wrong positive acknowledgment or unknown final audit in any window. Within a phase, compare sums over the six equal-sized deployments. Require no increase in either raw post-withdrawal losses or excess over control for search and for unacknowledged matching orders. Report the transition cohort separately. Record per-stage waits and later writes as mechanism evidence. Never select a subset for the test or pool phases. Any failure of the checks limits the interpretation even with a small p-value.
