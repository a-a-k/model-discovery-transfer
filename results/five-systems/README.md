# Five applications · one withdrawal per deployment

Each line reports additional failed or late operations per 1,000. Raw counts are losses / starts. A dash marks an empty denominator. Early and whole windows overlap. These are individual observations, with no estimate of deployment-to-deployment variation.

Absence means traffic began after withdrawal. Command means traffic continued through withdrawal. The latter is the operational check. They use different deployments and time origins. Do not pool the two protocols.

The original structural projection (M0) always predicts zero. M1 keeps stale addresses. M2 refreshes after one representative contact. M3 uses all target contacts with refresh. Exact direct replay agrees with M3. The Train Ticket timer is a requested setting. Its effective value is unknown.

## deathstar

|Origin|Setting|Operation|Window, s|Control|Withdrawal|Observed|M0|M1|M2|M3|
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
|absence|regular|compose_post|2|0/1|0/1|0.00|0.00|500.00|61.82|61.82|
|absence|regular|compose_post|60|0/80|0/80|0.00|0.00|500.00|2.06|2.06|
|absence|regular|read_home_timeline|2|0/3|0/3|0.00|0.00|0.00|0.00|0.00|
|absence|regular|read_home_timeline|60|0/80|0/80|0.00|0.00|0.00|0.00|0.00|
|absence|regular|read_user_timeline|2|0/4|0/4|0.00|0.00|500.00|62.24|62.24|
|absence|regular|read_user_timeline|60|0/80|0/80|0.00|0.00|500.00|2.07|2.07|
|absence|deadline|compose_post|2|0/1|1/1|1000.00|0.00|500.00|249.32|249.32|
|absence|deadline|compose_post|60|0/80|2/80|25.00|0.00|500.00|8.31|8.31|
|absence|deadline|read_home_timeline|2|0/3|0/3|0.00|0.00|0.00|0.00|0.00|
|absence|deadline|read_home_timeline|60|0/80|0/80|0.00|0.00|0.00|0.00|0.00|
|absence|deadline|read_user_timeline|2|0/4|0/4|0.00|0.00|500.00|249.74|249.74|
|absence|deadline|read_user_timeline|60|0/80|0/80|0.00|0.00|500.00|8.32|8.32|
|command|regular|compose_post|2|0/3|0/3|0.00|0.00|500.00|61.82|61.82|
|command|regular|compose_post|60|0/80|0/80|0.00|0.00|500.00|2.06|2.06|
|command|regular|read_home_timeline|2|0/2|0/3|0.00|0.00|0.00|0.00|0.00|
|command|regular|read_home_timeline|60|0/80|0/80|0.00|0.00|0.00|0.00|0.00|
|command|regular|read_user_timeline|2|0/3|1/3|333.33|0.00|500.00|62.24|62.24|
|command|regular|read_user_timeline|60|0/80|1/80|12.50|0.00|500.00|2.07|2.07|
|command|deadline|compose_post|2|0/3|1/3|333.33|0.00|500.00|249.32|249.32|
|command|deadline|compose_post|60|0/80|1/80|12.50|0.00|500.00|8.31|8.31|
|command|deadline|read_home_timeline|2|0/2|0/3|0.00|0.00|0.00|0.00|0.00|
|command|deadline|read_home_timeline|60|0/80|0/80|0.00|0.00|0.00|0.00|0.00|
|command|deadline|read_user_timeline|2|0/3|0/3|0.00|0.00|500.00|249.74|249.74|
|command|deadline|read_user_timeline|60|0/80|0/80|0.00|0.00|500.00|8.32|8.32|

## otel

|Origin|Setting|Operation|Window, s|Control|Withdrawal|Observed|M0|M1|M2|M3|
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
|absence|regular|browse_product|2|0/1|0/1|0.00|0.00|500.00|61.62|61.62|
|absence|regular|browse_product|60|0/80|0/80|0.00|0.00|500.00|2.05|2.05|
|absence|regular|add_to_cart|2|0/3|0/3|0.00|0.00|500.00|61.62|61.62|
|absence|regular|add_to_cart|60|0/80|0/80|0.00|0.00|500.00|2.05|2.05|
|absence|regular|checkout|2|0/4|1/4|250.00|0.00|1000.00|61.64|119.95|
|absence|regular|checkout|60|0/80|1/80|12.50|0.00|1000.00|2.05|4.00|
|absence|deadline|browse_product|2|0/1|0/1|0.00|0.00|500.00|249.12|249.12|
|absence|deadline|browse_product|60|0/80|0/80|0.00|0.00|500.00|8.30|8.30|
|absence|deadline|add_to_cart|2|0/3|1/3|333.33|0.00|500.00|249.12|249.12|
|absence|deadline|add_to_cart|60|0/80|2/80|25.00|0.00|500.00|8.30|8.30|
|absence|deadline|checkout|2|0/4|4/4|1000.00|0.00|1000.00|249.14|494.89|
|absence|deadline|checkout|60|0/80|7/80|87.50|0.00|1000.00|8.30|16.50|
|command|regular|browse_product|2|0/3|0/3|0.00|0.00|500.00|61.62|61.62|
|command|regular|browse_product|60|0/80|0/80|0.00|0.00|500.00|2.05|2.05|
|command|regular|add_to_cart|2|0/2|1/3|333.33|0.00|500.00|61.62|61.62|
|command|regular|add_to_cart|60|0/80|1/80|12.50|0.00|500.00|2.05|2.05|
|command|regular|checkout|2|0/3|1/3|333.33|0.00|1000.00|61.64|119.95|
|command|regular|checkout|60|0/80|1/80|12.50|0.00|1000.00|2.05|4.00|
|command|deadline|browse_product|2|0/3|0/3|0.00|0.00|500.00|249.12|249.12|
|command|deadline|browse_product|60|0/80|0/80|0.00|0.00|500.00|8.30|8.30|
|command|deadline|add_to_cart|2|0/2|0/3|0.00|0.00|500.00|249.12|249.12|
|command|deadline|add_to_cart|60|0/80|0/80|0.00|0.00|500.00|8.30|8.30|
|command|deadline|checkout|2|0/3|0/3|0.00|0.00|1000.00|249.14|494.89|
|command|deadline|checkout|60|0/80|0/80|0.00|0.00|1000.00|8.30|16.50|

## petclinic

|Origin|Setting|Operation|Window, s|Control|Withdrawal|Observed|M0|M1|M2|M3|
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
|absence|regular|list_owners|2|0/3|0/3|0.00|0.00|0.00|0.00|0.00|
|absence|regular|list_owners|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|
|absence|regular|owner_details_with_visits|2|0/2|0/2|0.00|0.00|500.00|57.54|57.54|
|absence|regular|owner_details_with_visits|60|0/60|0/60|0.00|0.00|500.00|1.92|1.92|
|absence|regular|create_visit|2|0/0|0/0|—|0.00|500.00|60.87|60.87|
|absence|regular|create_visit|60|0/60|0/60|0.00|0.00|500.00|2.03|2.03|
|absence|regular|list_vets|2|0/3|0/3|0.00|0.00|0.00|0.00|0.00|
|absence|regular|list_vets|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|
|absence|deadline|list_owners|2|0/3|0/3|0.00|0.00|0.00|0.00|0.00|
|absence|deadline|list_owners|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|
|absence|deadline|owner_details_with_visits|2|0/2|1/2|500.00|0.00|500.00|244.95|244.95|
|absence|deadline|owner_details_with_visits|60|0/60|1/60|16.67|0.00|500.00|8.17|8.17|
|absence|deadline|create_visit|2|0/0|0/0|—|0.00|500.00|248.36|248.36|
|absence|deadline|create_visit|60|0/60|0/60|0.00|0.00|500.00|8.28|8.28|
|absence|deadline|list_vets|2|0/3|0/3|0.00|0.00|0.00|0.00|0.00|
|absence|deadline|list_vets|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|
|command|regular|list_owners|2|0/2|0/3|0.00|0.00|0.00|0.00|0.00|
|command|regular|list_owners|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|
|command|regular|owner_details_with_visits|2|0/2|1/2|500.00|0.00|500.00|57.54|57.54|
|command|regular|owner_details_with_visits|60|0/60|1/60|16.67|0.00|500.00|1.92|1.92|
|command|regular|create_visit|2|0/2|0/2|0.00|0.00|500.00|60.87|60.87|
|command|regular|create_visit|60|0/60|0/60|0.00|0.00|500.00|2.03|2.03|
|command|regular|list_vets|2|0/2|0/2|0.00|0.00|0.00|0.00|0.00|
|command|regular|list_vets|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|
|command|deadline|list_owners|2|0/2|0/3|0.00|0.00|0.00|0.00|0.00|
|command|deadline|list_owners|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|
|command|deadline|owner_details_with_visits|2|0/2|1/2|500.00|0.00|500.00|244.95|244.95|
|command|deadline|owner_details_with_visits|60|0/60|1/60|16.67|0.00|500.00|8.17|8.17|
|command|deadline|create_visit|2|0/2|0/2|0.00|0.00|500.00|248.36|248.36|
|command|deadline|create_visit|60|0/60|0/60|0.00|0.00|500.00|8.28|8.28|
|command|deadline|list_vets|2|0/2|0/2|0.00|0.00|0.00|0.00|0.00|
|command|deadline|list_vets|60|0/60|0/60|0.00|0.00|0.00|0.00|0.00|

## fineract

|Origin|Setting|Operation|Window, s|Control|Withdrawal|Observed|M0|M1|M2|M3|
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
|absence|regular|read-account|2|0/238|61/198|308.08|0.00|333.33|83.33|83.33|
|absence|regular|read-account|36|0/4000|61/3963|15.39|0.00|333.33|4.63|4.63|
|absence|regular|deposit|2|0/40|8/36|222.22|0.00|333.33|83.33|83.33|
|absence|regular|deposit|36|0/1000|8/993|8.06|0.00|333.33|4.63|4.63|
|absence|deadline|read-account|2|0/238|71/201|353.23|0.00|333.33|166.67|166.67|
|absence|deadline|read-account|36|2/4000|128/3966|31.77|0.00|333.33|9.26|9.26|
|absence|deadline|deposit|2|21/40|8/37|-308.78|0.00|333.33|166.67|166.67|
|absence|deadline|deposit|36|61/1000|17/994|-43.90|0.00|333.33|9.26|9.26|
|command|regular|read-account|2|0/239|72/238|302.52|0.00|333.33|83.33|83.33|
|command|regular|read-account|36|0/4000|72/4000|18.00|0.00|333.33|4.63|4.63|
|command|regular|deposit|2|0/40|8/39|205.13|0.00|333.33|83.33|83.33|
|command|regular|deposit|36|0/1000|8/999|8.01|0.00|333.33|4.63|4.63|
|command|deadline|read-account|2|0/239|82/238|344.54|0.00|333.33|166.67|166.67|
|command|deadline|read-account|36|0/4000|117/4000|29.25|0.00|333.33|9.26|9.26|
|command|deadline|deposit|2|0/40|9/40|225.00|0.00|333.33|166.67|166.67|
|command|deadline|deposit|36|0/1000|14/1000|14.00|0.00|333.33|9.26|9.26|

## train-ticket

|Origin|Setting|Operation|Window, s|Control|Withdrawal|Observed|M0|M1|M2|M3|
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
|absence|regular|search|2|0/35|35/35|1000.00|0.00|992.25|321.77|957.51|
|absence|regular|search|29|0/460|460/460|1000.00|0.00|992.25|171.77|511.00|
|absence|regular|reserve|2|0/5|5/5|1000.00|0.00|847.35|322.09|817.32|
|absence|regular|reserve|29|0/115|115/115|1000.00|0.00|847.35|172.09|436.02|
|absence|deadline|search|2|0/35|0/35|0.00|0.00|992.25|159.93|471.61|
|absence|deadline|search|29|321/460|299/460|-47.83|0.00|992.25|11.03|32.52|
|absence|deadline|reserve|2|0/5|0/5|0.00|0.00|847.35|164.66|397.71|
|absence|deadline|reserve|29|85/115|81/115|-34.78|0.00|847.35|11.36|27.43|
|command|regular|search|2|0/35|5/35|142.86|0.00|992.25|321.77|957.51|
|command|regular|search|29|0/460|5/460|10.87|0.00|992.25|171.77|511.00|
|command|regular|reserve|2|0/5|2/5|400.00|0.00|847.35|322.09|817.32|
|command|regular|reserve|29|0/115|40/115|347.83|0.00|847.35|172.09|436.02|
|command|deadline|search|2|0/35|33/35|942.86|0.00|992.25|159.93|471.61|
|command|deadline|search|29|377/460|453/460|165.22|0.00|992.25|11.03|32.52|
|command|deadline|reserve|2|0/5|5/5|1000.00|0.00|847.35|164.66|397.71|
|command|deadline|reserve|29|101/115|115/115|121.74|0.00|847.35|11.36|27.43|

## Recorded job time

Includes setup, waits, failed jobs and repeat attempts for the listed collection, prediction and validation workflows. The reporting job and human effort are excluded. This total does not isolate method cost.

* [Run 49144915446](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49144915446) · 33.2 runner minutes across 5 jobs, 1 unsuccessful.
* [Run 49145249108](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49145249108) · 4.3 runner minutes across 2 jobs, 0 unsuccessful.
* [Run 49145502355](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49145502355) · 17.6 runner minutes across 5 jobs, 0 unsuccessful.
* [Run 49146096253](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49146096253) · 97.9 runner minutes across 11 jobs, 2 unsuccessful.
* [Run 49146280075](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49146280075) · 4.0 runner minutes across 2 jobs, 0 unsuccessful.
* [Run 49146391755](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49146391755) · 4.7 runner minutes across 2 jobs, 0 unsuccessful.
* [Run 49146973116](https://github.com/a-a-k/model-discovery-transfer/actions/runs/49146973116) · 93.9 runner minutes across 11 jobs, 0 unsuccessful.
