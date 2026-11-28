"""Publish the four registered configurations, including unresolved cells."""
import argparse
import csv
import os
from pathlib import Path

from .campaign import read
from .live import OPERATIONS, require_actions, save


def measure_at(data, rate):
    return next((rung for rung in data.get("rungs",[]) if rung["rate"] == rate), {})


def assemble(root, output):
    rows = []
    flat = []
    markdown = ["# Healthy capacity qualification", "",
        "A confirmed C is the highest passing tested rate adjacent to a reproducibly failing rate.", "",
        "Each pair shows requested → observed operations/s from start timestamps, followed by correct within 2 s / offered and p95 for reads and writes.", "",
        "| System | Replicas | C | Exploration L / H or last attempt | Confirmation L / H | Result |",
        "|---|---:|---:|---|---|---|"]
    for system, ops in OPERATIONS.items():
        for replicas in (2, 3):
            prefix = f"capacity-{system}-{replicas}"
            reports = {}
            jobs = {}
            for phase in ("explore", "confirm"):
                folder = root/f"{prefix}-{phase}"
                source = folder/f"{phase}.json"
                job = folder/"job.json"
                jobs[phase] = read(job) if job.is_file() else None
                reports[phase] = read(source) if source.is_file() else {"status": "report_missing"}
                report = reports[phase]
                if jobs[phase]:
                    info = jobs[phase]
                    if (info["system"],info["replicas"],info["phase"]) != (system,replicas,phase):
                        raise ValueError(f"Mismatched job evidence in {folder}")
                    if os.environ.get("GITHUB_RUN_ID") and (str(info["run_id"]),info["source_sha"]) != (
                        os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_SHA"]
                    ):
                        raise ValueError(f"Wrong experiment source in {folder}")
                    if report["status"] in ("running","report_missing"):
                        report["status"] = info["status"]
                if source.is_file() and (report["system"],report["replicas"],report["phase"]) != (system,replicas,phase):
                    raise ValueError(f"Mismatched report in {folder}")
            explore, confirm = reports["explore"], reports["confirm"]
            low, high = explore.get("low"), explore.get("high")
            repeat = (low is not None and high == 2*low
                and all(measure_at(data,low).get("status") == "pass"
                        and measure_at(data,high).get("status") == "fail" for data in (explore,confirm)))
            capacity = low if repeat else None
            if repeat:
                reason = measure_at(confirm,high)["reason"]
            elif high is not None:
                reason = "confirmation_"+confirm["status"]
                if len(confirm.get("rungs",[])) == 2 and all(r["status"] != "unresolved" for r in confirm["rungs"]):
                    reason = "confirmation_disagrees"
            else:
                reason = explore["status"]
                if reason == "report_missing" and jobs["explore"]:
                    reason = jobs["explore"]["status"]
            rows.append({"system":system,"replicas":replicas,"C":capacity,"observed_lower_bound":low,
                         "first_failing_neighbor":high,"reason":reason,"phases":reports,"jobs":jobs,
                         "candidate_withdrawal_rates":([capacity,(replicas-1)*capacity/replicas] if repeat else None)})
            item = {"system":system,"replicas":replicas,"C":capacity,"observed_lower_bound":low,
                    "first_failing_neighbor":high,"reason":reason}
            display = []
            for phase, data in reports.items():
                item[phase+"_job_seconds"] = jobs[phase].get("elapsed_seconds") if jobs[phase] else None
                item[phase+"_status"] = data["status"]
                terminal = data.get("rungs",[])[-1:]
                item[phase+"_terminal_rate"] = terminal[0]["rate"] if terminal else None
                item[phase+"_terminal_reason"] = terminal[0]["reason"] if terminal else None
                fields = []
                for label, rate in (("low",low),("high",high),("last",item[phase+"_terminal_rate"])):
                    rung = measure_at(data,rate)
                    prefix = f"{phase}_{label}"
                    for metric in ("rate","started_per_second","status","reason","dropped"):
                        item[f"{prefix}_{metric}"] = rung.get(metric)
                    schedule = rung.get("schedule",{})
                    for metric in ("observed_start_rate","p95_start_delay_ms","max_start_delay_ms"):
                        item[f"{prefix}_{metric}"] = schedule.get(metric)
                    rendered = []
                    for kind, op in zip(("read","write"),ops):
                        measurements = rung.get("operations",{}).get(op,{})
                        for metric in ("offered","started","completed","completed_by_2s","correct_by_2s","correct_fraction","p95_ms","timeouts"):
                            item[f"{prefix}_{kind}_{metric}"] = measurements.get(metric)
                        if measurements:
                            rendered.append(f"{measurements['correct_by_2s']}/{measurements['offered']}, {measurements['p95_ms']} ms")
                    observed = schedule.get("observed_start_rate")
                    actual = f"{observed:.2f}" if observed is not None else "n/a"
                    fields.append(f"{rate:g} → {actual} ({', '.join(rendered)})" if rendered else "—")
                last_index = 2 if phase == "explore" and high is None and item[phase+"_terminal_rate"] != low else 1
                display.append(" / ".join((fields[0],fields[last_index])))
            flat.append(item)
            markdown.append(f"| {system} | {replicas} | {capacity if repeat else '—'} | {display[0]} | {display[1]} | {reason.replace('_',' ')} |")
    output.mkdir(parents=True,exist_ok=True)
    save(output/"capacity.json",{"cells":rows,"deadline_seconds":2,"correctness_threshold":.99})
    (output/"README.md").write_text("\n".join(markdown)+"\n",encoding="utf-8")
    with (output/"capacity.csv").open("w",newline="",encoding="utf-8") as stream:
        writer = csv.DictWriter(stream,fieldnames=list(flat[0]))
        writer.writeheader()
        writer.writerows(flat)
    return rows


if __name__ == "__main__":
    require_actions()
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs",type=Path,default=Path("inputs"))
    parser.add_argument("--output",type=Path,default=Path("publication"))
    options = parser.parse_args()
    assemble(options.inputs,options.output)
