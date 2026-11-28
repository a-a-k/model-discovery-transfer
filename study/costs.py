"""Record GitHub-reported runner time, including unsuccessful technical and pilot series."""
import datetime as dt
import json
import os
from pathlib import Path

import requests

from .live import require_actions, save


def pages(path, key):
    url = "https://api.github.com/repos/" + os.environ["GITHUB_REPOSITORY"] + path
    headers = {"Authorization":"Bearer "+os.environ["GH_TOKEN"], "Accept":"application/vnd.github+json"}
    rows=[]
    while url:
        response=requests.get(url,headers=headers,timeout=45)
        response.raise_for_status()
        rows.extend(response.json()[key])
        url=response.links.get("next",{}).get("url")
    return rows


def elapsed(start, end):
    if not start or not end:
        return None
    def instant(s):
        return dt.datetime.fromisoformat(s.replace("Z","+00:00"))
    return (instant(end)-instant(start)).total_seconds()/60


def collect():
    runs=pages("/actions/runs?per_page=100","workflow_runs")
    rows=[]
    for run in runs:
        if run["name"] not in ("Runtime qualification","Transfer experiment"):
            continue
        for attempt in range(1,run["run_attempt"]+1):
            jobs=pages(f"/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100","jobs")
            for j in jobs:
                rows.append({"series":run["display_title"],"workflow":run["name"],"id":run["id"],
                    "attempt":attempt,"job":j["name"],"status":j["status"],"conclusion":j["conclusion"],
                    "start":j["started_at"],"end":j["completed_at"],
                    "minutes":elapsed(j["started_at"],j["completed_at"]),"link":j["html_url"]})
    save(Path("publication/actions-costs.json"),{"captured_at":dt.datetime.now(dt.timezone.utc).isoformat(),
        "run":os.environ["GITHUB_RUN_ID"],"jobs":rows,
        "scope":"Every visible attempt through this report. A running report job has an open end time."})


if __name__=="__main__":
    require_actions()
    collect()
