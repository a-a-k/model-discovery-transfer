"""Build a public, stratified comparison on Actions from archived forecasts and deployments."""
import csv
import gzip
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import os
import subprocess
import sys
from collections import Counter

from .five_model import OPS, INTERVAL, DEADLINE, MODES, WINDOW
from .five_validate import score
from .five_cost import benchmark
from .live import require_actions, save


def read(p):
    return json.loads(p.read_bytes())


def gh(*args):
    return subprocess.check_output(["gh",*args],text=True)


def retrieve(run,name,file,archive,replay):
    local=archive/str(run)/name/(file+".gz")
    if replay:
        return gzip.decompress(local.read_bytes())
    folder=Path("inputs")/str(run)/name
    if not folder.exists():
        gh("run","download",str(run),"-n",name,"-D",str(folder))
    payload=(folder/file).read_bytes()
    local.parent.mkdir(parents=True,exist_ok=True)
    local.write_bytes(gzip.compress(payload,mtime=0))
    return payload


def table(path,rows):
    if not rows:
        raise ValueError("Empty table")
    with path.open("w",newline="") as out:
        writer=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def costs(runs,out):
    result=[]
    for run in sorted(runs):
        jobs=json.loads(gh("api",f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run}/jobs?filter=all&per_page=100"))
        if jobs["total_count"]!=len(jobs["jobs"]):
            raise ValueError("Missing jobs")
        for j in jobs["jobs"]:
            if j["status"]!="completed":
                raise ValueError("Job still running")
            seconds=lambda item:(datetime.fromisoformat(item["completed_at"])-datetime.fromisoformat(item["started_at"])).total_seconds()
            waits=sum(seconds(step) for step in j["steps"] if step["name"].startswith(("Verify the prospectively","Fetch the registered")))
            result.append(dict(run=run,job=j["id"],role=j["name"],conclusion=j["conclusion"],
                               started=j["started_at"],finished=j["completed_at"],seconds=seconds(j),
                               waiting_and_download_seconds=waits))
    table(out/"jobs.csv",result)
    return result


def verify(data,prediction,period):
    system=data["system"]
    expected=score(prediction,period,data["windows"])
    if expected!=data["cells"] or data["period_ms"]!=period:
        raise ValueError("Scoring mismatch")
    keys={(row["operation"],row["window_ms"]) for row in expected}
    if keys!={(op,t) for op in OPS[system] for t in (DEADLINE,WINDOW[system])} or len(keys)!=len(expected):
        raise ValueError("Unexpected cells")
    control=data["windows"]["control"]["rows"]
    fault=data["windows"]["fault"]["rows"]
    if [x["op"] for x in control]!=[x["op"] for x in fault]:
        # k6 logs completion order. Compare counts since completion order can change.
        if Counter(x["op"] for x in control)!=Counter(x["op"] for x in fault):
            raise ValueError("Different operation mix")
    return expected


def summarize(system,profile,doc,prediction):
    period=INTERVAL[system] if profile=="regular" else DEADLINE
    for cell in verify(doc,prediction,period):
        op=cell["operation"]
        forecast=prediction["operations"][op]
        result=dict(system=system,profile=profile,period_ms=period,op=op,window_ms=cell["window_ms"],
                    alignment=doc.get("alignment","absence"),
                    validation_run=doc["run"],slot=doc["slot"],healthy_available=forecast["complete"],
                    offered=forecast["offered"],healthy_client_linked=forecast["ack_joined"])
        for label in ("control","fault"):
            result.update({label+"_"+key:v for key,v in cell[label].items()})
            # Exploratory time check, independent of the scoring contrasts.
            eligible=[r for r in doc["windows"][label]["rows"] if r["op"]==op and not r.get("outside")
                      and 0<=r["ms"]<cell["window_ms"]]
            post=[r for r in eligible if r["ms"]>=period]
            result[label+"_last_loss_start_ms"]=max((r["ms"] for r in eligible if not r["ok"]),default=None)
            result[label+"_post_interval_starts"]=len(post)
            result[label+"_post_interval_lost"]=sum(not r["ok"] for r in post)
            for key in ("first_ms","command_to_origin_ms"):
                result[label+"_"+key]=doc["windows"][label][key]
        result["observed_per_1000"]=cell.get("delta")
        for mode,x in cell["expected"].items():
            result[mode]=x
            result["error_"+mode]=cell.get("absolute_error",{}).get(mode)
        # Sensitivity only. Assumes one distinct offered operation per complete route.
        ratio=forecast["complete"]/forecast["offered"]
        if ratio>1:
            raise ValueError("More complete routes than offers")
        result["M3_missing_low"]=result["M3"]*ratio
        result["M3_missing_high"]=result["M3"]*ratio+1000*(1-ratio)
        yield result


def contrasts(rows):
    paired={}
    for row in rows:
        key=(row["system"],row["alignment"],row["op"],row["window_ms"])
        group=paired.setdefault(key,{})
        if row["profile"] in group:
            raise ValueError("Duplicate setting")
        group[row["profile"]]=row
    for (system,alignment,op,w),group in paired.items():
        a,b=group["regular"],group["deadline"]
        out=dict(system=system,origin=alignment,operation=op,window_ms=w)
        delta=None if None in (a["observed_per_1000"],b["observed_per_1000"]) else (
            b["observed_per_1000"]-a["observed_per_1000"])
        out["observed_change"]=delta
        for m in (*MODES,"direct","M3_independent"):
            out[m+"_change"]=b[m]-a[m]
            out[m+"_change_error"]=None if delta is None else abs(delta-out[m+"_change"])
        for method in ("M0","M1","M2","direct"):
            left,right=b["error_M3"],b["error_"+method]
            out["changed_error_M3_minus_"+method]=None if None in (left,right) else left-right
        yield out


def display(rows,jobs):
    def fmt(value):
        return "—" if value is None else f"{value:.2f}"
    lines=["# Five applications · one withdrawal per deployment","",
           "Each line reports additional failed or late operations per 1,000. Raw counts are losses / starts. A dash marks an empty denominator. Early and whole windows overlap. These are individual observations, with no estimate of deployment-to-deployment variation.","",
           "Absence means traffic began after withdrawal. Command means traffic continued through withdrawal. The latter is the operational check. They use different deployments and time origins. Do not pool the two protocols.","",
           "The original structural projection (M0) always predicts zero. M1 keeps stale addresses. M2 refreshes after one representative contact. M3 uses all target contacts with refresh. Exact direct replay agrees with M3. The Train Ticket timer is a requested setting. Its effective value is unknown.",""]
    for system in OPS:
        lines.extend([f"## {system}","","|Origin|Setting|Operation|Window, s|Control|Withdrawal|Observed|M0|M1|M2|M3|",
                      "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for r in rows:
            if r["system"]!=system:
                continue
            vs=[r["alignment"],r["profile"],r["op"],str(r["window_ms"]//1000)]
            for key in ("control","fault"):
                vs.append(f"{r[key+'_lost']}/{r[key+'_n']}")
            lines.append("|"+"|".join(vs+[fmt(r[k]) for k in ("observed_per_1000",*MODES)])+"|")
        lines.append("")
    lines.append("## Recorded job time")
    lines.append("")
    lines.append("Includes setup, waits, failed jobs and repeat attempts for the listed collection, prediction and validation workflows. The reporting job and human effort are excluded. This total does not isolate method cost.")
    lines.append("")
    for run in sorted({j["run"] for j in jobs}):
        selected=[j for j in jobs if j["run"]==run]
        total=sum(j["seconds"] for j in selected)
        failed=sum(j["conclusion"]!="success" for j in selected)
        lines.append(f"* [Run {run}](https://github.com/a-a-k/model-discovery-transfer/actions/runs/{run}) · {total/60:.1f} runner minutes across {len(selected)} jobs, {failed} unsuccessful.")
    return "\n".join(lines)+"\n"


def main():
    require_actions()
    manifest=read(Path("protocol/five-validation-sources.json"))
    out=Path("publication")
    out.mkdir()
    replay="--replay" in sys.argv
    archive=Path("results/five-systems/evidence") if replay else out/"evidence"
    def fetch(run,name,file):
        return retrieve(run,name,file,archive,replay)
    rows=[]
    timing=[]
    systems=read(Path("protocol/five-sources.json"))
    runs=set(systems.values())|{manifest["forecast"],manifest["default"],*manifest["repeat"].values()}
    runs.update({manifest["continuous"],*manifest["stream_repeat"].values()})
    for system,source in systems.items():
        payload=fetch(manifest["forecast"],"prediction-"+system,"publication/forecast.json")
        digest=sha256(payload).hexdigest()
        if digest!=fetch(manifest["forecast"],"prediction-"+system,"publication/SHA256SUMS").decode().split()[0]:
            raise ValueError("Forecast digest mismatch")
        pred=json.loads(payload)
        if pred["system"]!=system or pred["capture_run"]!=source:
            raise ValueError("Wrong source")
        raw=fetch(source,"healthy-"+system,"healthy.json")
        if system in ("fineract","train-ticket"):
            fetch(source,"healthy-"+system,"driver.json")
        if sha256(raw).hexdigest()!=pred["input_sha256"]:
            raise ValueError("Healthy digest mismatch")
        timing.extend(benchmark(json.loads(raw),pred))
        save(out/"forecasts"/f"{system}.json",pred)
        for kind,origin,base,retries in (("validation","absence","default","repeat"),
                                         ("stream","command","continuous","stream_repeat")):
            seeds=set()
            for profile in ("regular","deadline"):
                run=manifest[retries].get(system+"/"+profile,manifest[base])
                doc=json.loads(fetch(run,f"{kind}-{system}-{profile}","validation.json"))
                if (doc["system"],doc["profile"],doc["run"],doc["forecast_sha256"])!=(system,profile,run,digest):
                    raise ValueError("Mismatch in validation archive")
                if doc.get("alignment","absence")!=origin:
                    raise ValueError("Unexpected time reference")
                seeds.add((doc["seed"],doc["slot"]))
                rows.extend(summarize(system,profile,doc,pred))
            if len(seeds)!=1:
                raise ValueError("Different withdrawal assignments")
    table(out/"cells.csv",rows)
    table(out/"contrasts.csv",list(contrasts(rows)))
    table(out/"cpu.csv",timing)
    if replay:
        for name in ("cells.csv","contrasts.csv"):
            if (out/name).read_bytes()!=(archive.parent/name).read_bytes():
                raise ValueError("Changed score tables")
        print("Reproduced the archived scores")
        return
    jobs=costs(runs,out)
    md=display(rows,jobs)
    (out/"README.md").write_text(md)
    Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(md)
    listing="".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}\n"
                    for p in sorted(out.rglob("*")) if p.is_file())
    (out/"SHA256SUMS").write_text(listing)
    print(md)


if __name__=="__main__":
    main()
