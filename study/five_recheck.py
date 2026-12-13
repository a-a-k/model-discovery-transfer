"""Audit and export fresh Train Ticket outcomes separately from the original estimates."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
from .five_diagnosis_report import export, OUT
from .five_report import summarize
from .five_validate import control_quality
from .live import require_actions

SOURCE="49155455627"
ROOT=Path("results/five-systems/evidence")


def main():
    require_actions()
    OUT.mkdir()
    forecast=gzip.decompress((ROOT/"49145502355/prediction-train-ticket/publication/forecast.json.gz").read_bytes())
    digest=hashlib.sha256(forecast).hexdigest()
    table=[]
    for setting in ("regular","deadline"):
        name="stream-train-ticket-"+setting
        folder=Path("inputs")/name
        subprocess.run(["gh","run","download",SOURCE,"-n",name,"-D",str(folder)],check=True)
        payload=(folder/"validation.json").read_bytes()
        data=json.loads(payload)
        original=json.loads(gzip.decompress((ROOT/"49146973116"/name/"validation.json.gz").read_bytes()))
        for key in ("seed","slot","profile","system","alignment","forecast_sha256","period_ms"):
            if original[key]!=data[key]:
                raise ValueError("Changed "+key)
        if data["run"]!=SOURCE or data["forecast_sha256"]!=digest or data["obi_started_in_validation"] is not False:
            raise ValueError("Incorrect validation input")
        for label in ("control","fault"):
            for doc in (original,data):
                ops=[r["op"] for r in doc["windows"][label]["rows"]]
                if ops.count("search")!=460 or ops.count("reserve")!=115 or len(ops)!=575:
                    raise ValueError("Changed number or mix of arrivals")
        quality=control_quality("train-ticket",data["windows"]["control"]["rows"])
        if quality!=data["control_quality"]:
            raise ValueError("Control flag mismatch")
        for cell in summarize("train-ticket",setting,data,json.loads(forecast)):
            cell["control_meets_objective"]=quality[cell["op"]]["meets_objective"]
            table.append(cell)
            print(setting,cell["op"],cell["window_ms"],"control",cell["control_lost"],cell["control_n"],
                  "fault",cell["fault_lost"],cell["fault_n"],"observed",cell["observed_per_1000"],
                  "M2",cell["M2"],"M3",cell["M3"])
        (OUT/(name+".json.gz")).write_bytes(gzip.compress(payload,mtime=0))
    export("recheck.csv",table)
    (OUT/"SHA256SUMS").write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                              for p in sorted(OUT.iterdir()) if p.is_file()))


if __name__=="__main__":
    main()
