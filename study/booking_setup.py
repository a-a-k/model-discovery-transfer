"""Pre-traffic passenger setup only. Never retry a measured booking."""
from pathlib import Path
import time
import requests

from .fixtures import ContactServerError, key
from .live import save


def prepare_contacts(fixtures,block,ops,build,travel_date,customers):
    started=time.monotonic()
    stats=dict(block=block,mode="serial",requested=ops.count("reserve"),prepared=0,incidents=[])
    path=Path("publication")/f"setup-{block}.json"
    rows=[]
    try:
        for i,op in enumerate(ops):
            try:
                row=build((i,op))
            except (requests.Timeout,requests.ConnectionError,ContactServerError) as error:
                if op!="reserve":
                    raise
                event=dict(index=i,reason=type(error).__name__,status=getattr(error,"status",None),
                           replacement="incomplete")
                stats["incidents"].append(event)
                save(path,stats)
                fresh=fixtures.register_ticket_user(f"new-contact/{block}/{i}")
                if fresh[0] == (customers[i][0] if i in customers else fixtures.user):
                    raise ValueError("Replacement account was reused")
                tag=f"{fixtures.namespace}/{block}/{i}"
                row=fixtures.item(op,tag+"/new-contact",travel_date,fresh)
                if row["document"]==key(tag)[:18] or row["user"]!=fresh[0]:
                    raise ValueError("Ambiguous contact identity")
                event["replacement"]="ready"
            rows.append(row)
            stats["prepared"]+=int(op=="reserve")
        return rows
    finally:
        stats["seconds"]=round(time.monotonic()-started,3)
        save(path,stats)
        print("SETUP",stats,flush=True)
