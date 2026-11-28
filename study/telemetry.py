"""Reduce the collector's OTLP JSON to observed spans and preserve source provenance."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

CONTRACTS = {
    "read-account": ("fineract","GET","/fineract-provider/api/v1/savingsaccounts/{id}",["fineract"]),
    "deposit": ("fineract","POST","/fineract-provider/api/v1/savingsaccounts/{id}/transactions",["fineract"]),
    "search": ("ts-gateway-service","POST","/api/v1/travelservice/trips/left",
               ["ts-travel-service","ts-basic-service"]),
    "reserve": ("ts-gateway-service","POST","/api/v1/preserveservice/preserve",
                ["ts-preserve-service","ts-security-service","ts-contacts-service","ts-order-service","ts-user-service"]),
}
KEEP={"http.route","http.request.method","http.method","url.path","http.target","server.address",
      "server.port","db.system","db.system.name","db.namespace","network.protocol.name","rpc.system"}
KINDS={0:"unspecified",1:"internal",2:"server",3:"client",4:"producer",5:"consumer"}


def attrs(items):
    return {i["key"]:next(iter(i.get("value",{}).values()),"") for i in items}


def operation_for(path, method):
    path=str(path).split("?")[0].rstrip("/")
    for op,(_,verb,route,_) in CONTRACTS.items():
        if method and method.upper()!=verb:
            continue
        pattern=re.escape(route).replace(re.escape("{id}"),r"(?:[0-9]+|\{[^/]+\}|:[^/]+)")
        if re.search(pattern+"$",path) or (op in ("read-account","deposit") and
            re.search(pattern.replace("/fineract\\-provider","")+"$",path)):
            return op
    return None


def span_route(attributes, name):
    for key in ("http.route","url.path","http.target","url.full","http.url","url"):
        value=attributes.get(key)
        if isinstance(value,str) and value:
            clean=urlsplit(value).path if "://" in value else value.split("?")[0]
            if clean:
                return clean
    return name.split(" ",1)[-1].split("?")[0]


def timestamp(ns):
    return dt.datetime.fromtimestamp(int(ns)/1e9,dt.timezone.utc).isoformat().replace("+00:00","Z")


def normalize(path, source, windows, external, diagnostics=None):
    """Use actual client trace IDs or an observed route inside the measurement windows."""
    traces={}
    if not path.is_file():
        return []
    with path.open() as f:
        for line in f:
            if not line.strip():
                continue
            packet=json.loads(line)
            for resource in packet.get("resourceSpans",[]):
                meta=attrs(resource.get("resource",{}).get("attributes",[]))
                service=meta.get("service.name","")
                if not isinstance(service,str) or not service:
                    continue
                for scope in resource.get("scopeSpans",[]):
                    for s in scope.get("spans",[]):
                        start=int(s.get("startTimeUnixNano",0))/1e9
                        if not any(lo<=start<=hi for lo,hi in windows):
                            continue
                        raw=attrs(s.get("attributes",[]))
                        fields={k:v for k,v in raw.items() if k in KEEP}
                        kind=s.get("kind",0)
                        kind=KINDS.get(kind,str(kind).lower().removeprefix("span_kind_"))
                        tid=s["traceId"].lower()
                        name=s.get("name","")
                        method=str(fields.get("http.request.method",fields.get("http.method","")))
                        route=span_route(raw,name)
                        op=operation_for(route,method)
                        if diagnostics is not None:
                            diagnostics["services"][service]=diagnostics["services"].get(service,0)+1
                            diagnostics["spans"]+=1
                            if any(k in raw for k in ("db.system","db.system.name")):
                                diagnostics["database_spans"]+=1
                        if kind=="server" and op and service==CONTRACTS[op][0]:
                            fields["http.route"]=CONTRACTS[op][2]
                            fields["http.request.method"]=CONTRACTS[op][1]
                        # SQL statement text, HTTP headers and payloads are not exported.
                        if "db.system" in fields or "db.system.name" in fields:
                            name="database operation"
                        row={"trace_id":tid,"span_id":s["spanId"].lower(),"parent_span_id":s.get("parentSpanId","").lower(),
                            "service":service,"name":name.split("?")[0][:180],"kind":kind,"attributes":fields,
                            "start_time":timestamp(s["startTimeUnixNano"]),"end_time":timestamp(s["endTimeUnixNano"])}
                        traces.setdefault(tid,[]).append(row)
    selected=[]
    for tid,spans in traces.items():
        operations={external[tid]} if tid in external else set()
        for span in spans:
            if span["kind"]=="server":
                fields=span["attributes"]
                op=operation_for(fields.get("http.route",fields.get("url.path",span["name"])),str(fields.get("http.request.method","")))
                if op and span["service"]==CONTRACTS[op][0]:
                    operations.add(op)
        if len(operations)==1:
            selected.append({"source":source,"op":next(iter(operations)),"spans":spans})
    return selected


def witnesses(groups, op):
    entry,_,_,targets=CONTRACTS[op]
    for g in groups:
        if g["op"]!=op:
            continue
        spans=g["spans"]
        byid={s["span_id"]:s for s in spans}
        roots=[s for s in spans if s["kind"]=="server" and s["service"]==entry]
        for root in roots:
            descendants={root["span_id"]}
            while True:
                following=descendants|{sid for sid,s in byid.items() if s["parent_span_id"] in descendants}
                if following==descendants:
                    break
                descendants=following
            children=[byid[k] for k in descendants]
            seen={s["service"] for s in children}
            db=any(str(s["attributes"].get("db.system.name",s["attributes"].get("db.system",""))).lower()
                   in ("postgresql","postgres") for s in children)
            if set(targets)<=seen and (entry!="fineract" or db):
                return {"trace":root["trace_id"],"span":root["span_id"],"source":g["source"],
                    "services":sorted(seen),"postgresql_client_witness":db}
    return None


def bering_spans(groups,op):
    rows=[]
    for g in groups:
        if g["op"]!=op:
            continue
        # Acquisitions are independent. Namespace trace IDs across collectors without changing their ancestry.
        for item in g["spans"]:
            row=dict(item)
            row["trace_id"]=hashlib.sha256((g["source"]+"/"+row["trace_id"]).encode()).hexdigest()[:32]
            rows.append(row)
    return rows
