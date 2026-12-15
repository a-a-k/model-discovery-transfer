"""Locate the two-second deadline in the archived order creation path."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
from statistics import median

from .booking_factor_report import deadline_counts
from .booking_refresh_report import RUN, REV
from .five_diagnosis_report import OUT, export
from .live import require_actions


def gap(row):
    ends=[t for t,k,v in row["stages"] if k=="verify" and v=="response"]
    starts=[t for t,k,v in row["stages"] if k=="create" and v=="begin"]
    if len(ends)==len(starts)==1 and starts[0]>=ends[0]:
        return starts[0]-ends[0]


def main():
    require_actions()
    base=Path("results/booking-refresh")
    OUT.mkdir()
    rows=[]
    for line in (base/"SHA256SUMS").read_text().splitlines():
        expected,name=line.split("  ")
        if not name.endswith(".gz") or name.endswith("-partial.json.gz"):
            continue
        payload=(base/name).read_bytes()
        if sha256(payload).hexdigest()!=expected:
            raise ValueError(name)
        doc=json.loads(gzip.decompress(payload))
        if (doc["run"],doc["revision"])!=(RUN,REV):
            raise ValueError("Wrong input")
        for window in ("control","fault"):
            records=[r for r in doc["reservations"] if r["block"]==window]
            if len(records)!=115:
                raise ValueError("Incomplete window")
            gaps=[g for r in records if (g:=gap(r)) is not None]
            rows.append(dict(phase=doc["phase"],pair=doc["pair"],arm=doc["arm"],window=window,
                             **deadline_counts(records),measured_gaps=len(gaps),
                             median_gap_ms=median(gaps) if gaps else None,
                             gap_over_2s=sum(t>2000 for t in gaps)))
    if len(rows)!=46:
        raise ValueError("Expected 23 measured deployments")
    export("deadlines.csv",rows)
    print((OUT/"deadlines.csv").read_text())


if __name__=="__main__":
    main()
