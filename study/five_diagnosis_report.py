"""Summarize the diagnostic artifacts on GitHub. No pooling across settings or operations."""
import csv
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
from .live import require_actions

OUT=Path("publication")


def export(name,rows):
    with (OUT/name).open("w",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def collect(system,setting,run):
    folder=Path("inputs")/system/setting
    subprocess.run(["gh","run","download",run,"-n",f"diagnosis-{system}-{setting}","-D",str(folder)],check=True)
    payload=(folder/"diagnosis.json").read_bytes()
    data=json.loads(payload)
    if data["profile"]!=setting or data["run"]!=run:
        raise ValueError("Mismatched diagnostic")
    (OUT/f"{system}-{setting}.json.gz").write_bytes(gzip.compress(payload,mtime=0))
    return data


def rail(data):
    for label,block in data["blocks"].items():
        for op,r in block["outcomes"].items():
            yield dict(run=data["run"],setting=data["profile"],block=label,op=op,total_block_started=block["started"],
                generator_drops=block["dropped"],n=r["n"],failed=r["lost"],timeout=r["timeouts"],
                median_ms=r["median_ms"],p95_ms=r["p95_ms"],first_failed_start_ms=r["first_loss_ms"],
                registered_order=block["registered"],same_pod_ids=data["stable_identities"],
                cpu_pressure_pct=block["pressure_pct"].get("cpu"),
                memory_pressure_pct=block["pressure_pct"].get("memory"),io_pressure_pct=block["pressure_pct"].get("io"))


def clients(data):
    for k,v in data["client_lists"].items():
        yield dict(run=data["run"],setting=data["profile"],service=k,
                   **{key:value for key,value in v.items() if key!="intervals_ms"})


def bank(data):
    lo,hi=data["down_bounds_ms"]
    down=next(r for r in data["stats"] if r["status"].startswith("DOWN"))
    duration=int(down["check_duration"])
    for key,values in data["summary"].items():
        label,op=key.split("/")
        rows=[r for r in data["attempts"] if r["block"]==label and r["op"]==op]
        delayed=[r for r in rows if not r["ok"] and r["ms"]>=data["period_ms"]]
        late_write=[r for r in rows if r["timeout"] and op=="deposit"]
        yield dict(run=data["run"],setting=data["profile"],period_ms=data["period_ms"],block=label,op=op,
                   victim=data["victim"],exit_ms=data["exit_ms"],down_low_ms=lo,down_high_ms=hi,
                   check_status=down["check_status"],check_duration_ms=duration,
                   estimated_check_start_low_ms=round(lo-duration,3),estimated_check_start_high_ms=round(hi-duration,3),
                   **{k:v for k,v in values.items() if k!="failed_states"},
                   late_writes_no_matching_effect=sum(r["effect"] is False for r in late_write),
                   late_writes_effect_unknown=sum(r["effect"] is None for r in late_write),
                   after_period_to_victim=sum(r["backend"]==data["victim"] for r in delayed),
                   after_period_no_connection=sum(r["gateway"].get("connect_ms")==-1 for r in delayed))


def main():
    require_actions()
    OUT.mkdir()
    manifest=json.loads(Path("protocol/five-diagnoses.json").read_bytes())
    tables={"bank":[],"rail":[],"refresh":[]}
    for system,runs in manifest.items():
        for setting,run in runs.items():
            data=collect(system,setting,run)
            if system=="fineract":
                tables["bank"].extend(bank(data))
            else:
                tables["rail"].extend(rail(data))
                tables["refresh"].extend(clients(data))
    for name,rows in tables.items():
        export(name+".csv",rows)
        print((OUT/(name+".csv")).read_text())
    (OUT/"SHA256SUMS").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                              for p in sorted(OUT.iterdir()) if p.is_file()))


if __name__=="__main__":
    main()
