"""Single-withdrawal, operation-specific route extension. No throughput or queue model."""
from collections import Counter
from dataclasses import dataclass
from math import isclose, isfinite
from time import process_time_ns

# An intervention removes one uniformly selected instance. Intervals are milliseconds.
# The regular profile comes from each deployment. The alternative uses the operation deadline.
INTERVAL = {"deathstar":500, "otel":500, "petclinic":500, "fineract":1000, "train-ticket":30000}
SLOTS = {s:tuple("abc" if s in ("fineract","train-ticket") else "ab") for s in INTERVAL}
OPS = {"deathstar":("compose_post","read_home_timeline","read_user_timeline"),
       "otel":("browse_product","add_to_cart","checkout"),
       "petclinic":("list_owners","owner_details_with_visits","create_visit","list_vets"),
       "fineract":("read-account","deposit"), "train-ticket":("search","reserve")}
WINDOW = {"deathstar":60000,"otel":60000,"petclinic":60000,"fineract":36000,"train-ticket":29000}
DEADLINE=2000
MODES=("M0","M1","M2","M3")


@dataclass(frozen=True)
class Contact:
    offset: float
    client: str
    slot: str


def route(row, slots):
    if not row["complete"] or row["expected"] != len(row["contacts"]):
        raise ValueError("incomplete route")
    calls=tuple(Contact(*v) for v in row["contacts"])
    if any(not isfinite(c.offset) or c.offset<0 or c.slot not in slots or not c.client for c in calls):
        raise ValueError("invalid contact")
    if any(b.offset<a.offset for a,b in zip(calls,calls[1:])):
        raise ValueError("unordered contacts")
    return calls


def select(calls, mode):
    if mode not in MODES:
        raise ValueError("unknown model")
    if mode=="M0":
        return ()  # Conditional structural result, >=1 survivor and no other failures.
    if mode=="M2":
        return calls[:1]  # One logical encounter with the target service.
    return calls


def direct(calls, failed, updates, start, mode):
    """Literal short-circuit replay. A call at the refresh instant uses the new list."""
    for c in select(calls,mode):
        if c.slot==failed and (mode=="M1" or start+c.offset<updates[c.client]):
            return True
    return False


def thresholds(calls, mode):
    # A later visit to the same address by the same client cannot add exposure
    # under monotone removal. No assumption of independent calls in the request.
    first={}
    for c in select(calls,mode):
        first.setdefault(c.slot,{}).setdefault(c.client,c.offset)
    return first


def profile_loss(first, updates, start, mode):
    return sum(any(mode=="M1" or start+d<updates[c] for c,d in clients.items())
               for clients in first.values())


def conditional_batch(calls, slots, phases, start=0):
    """Exact losses under an explicit discrete JOINT distribution of client updates."""
    if len(set(slots))!=len(slots) or len(slots)<2 or start<0:
        raise ValueError("invalid intervention")
    if not isclose(sum(w for w,_ in phases),1,abs_tol=1e-12):
        raise ValueError("invalid joint weights")
    clients={c.client for c in calls}
    for w,updates in phases:
        if w<0 or not clients<=updates.keys() or any(t<0 or not isfinite(t) for t in updates.values()):
            raise ValueError("invalid update scenario")
    out={}
    for m in MODES:
        first=thresholds(calls,m)
        # Partition phase vectors only by decisions relevant to this request.
        partitions=Counter()
        for w,u in phases:
            signature=tuple(k for k,v in first.items() if profile_loss({k:v},u,start,m))
            partitions[signature]+=w
        out[m]=sum(w*len(k) for k,w in partitions.items())/len(slots)
    return out


def positive_area(length, period):
    # Integral of max(0,1-x/period) for 0 <= x < length.
    x=max(0,min(length,period))
    return x-x*x/(2*period)


def shared_area(delay,period,window):
    return (positive_area(delay+window,period)-positive_area(delay,period))/window


def independent_area(delays,period,window):
    # Exact integral of 1 - product(min(1,(t+d)/period)), split at changes of active clients.
    limits=sorted({0,window,*[period-d for d in delays if 0<period-d<window]})
    total=0.0
    for a,b in zip(limits,limits[1:]):
        poly=[1.0]
        for d in delays:
            if a+d>=period:
                continue
            nxt=[0.0]*(len(poly)+1)
            for j,x in enumerate(poly):
                nxt[j]+=x*(a+d)/period
                nxt[j+1]+=x/period
            poly=nxt
        total+=b-a-sum(v*(b-a)**(i+1)/(i+1) for i,v in enumerate(poly))
    return total/window


def compressed(paths,slots,periods,windows):
    """Compile equivalent threshold vectors once per operation and batch all settings."""
    full=Counter()
    single=Counter()
    for calls,n in paths.items():
        for v in thresholds(calls,"M3").values():
            full[tuple(sorted(v.values()))]+=n
        if calls:
            single[calls[0].offset]+=n
    norm=sum(paths.values())*len(slots)
    rows=[]
    for period in periods:
        for window in windows:
            shared=sum(n*shared_area(d[0],period,window) for d,n in full.items())/norm
            independent=sum(n*independent_area(d,period,window) for d,n in full.items())/norm
            rows.append(dict(period_ms=period,window_ms=window,M0=0.0,M1=sum(full.values())/norm,
                             M2=sum(n*shared_area(d,period,window) for d,n in single.items())/norm,
                             M3=shared,M3_independent=independent))
    return rows


def direct_sweep(paths,slots,periods,windows):
    """Cached direct reference for the common phase. Earliest hit determines the whole interval."""
    hist=Counter()
    for path,n in paths.items():
        remaining=set(slots)
        for call in path:
            if call.slot in remaining:
                remaining.remove(call.slot)
                hist[call.offset]+=n
                if not remaining:
                    break
    norm=sum(paths.values())*len(slots)
    return [sum(n*max(0,min(w,p-x))*(1-(x+max(0,min(w,p-x))/2)/p)
                for x,n in hist.items())/(w*norm) for p in periods for w in windows]


def evaluate(data,op):
    system=data["system"]
    slots=SLOTS[system]
    source=[r for r in data["rows"] if r["op"]==op]
    eligible=[r for r in source if r["complete"] and r["ok"] is not False]
    summary=dict(system=system,operation=op,seen=len(source),complete=len(eligible),
                 ack_joined=sum(r["ok"] is not None for r in source))
    if not eligible:
        return dict(summary,status="missing",profiles=[])
    start=process_time_ns()
    paths=Counter(route(row,slots) for row in eligible)
    parsed=process_time_ns()
    periods=(INTERVAL[system],DEADLINE)
    windows=(DEADLINE,WINDOW[system])
    batch=compressed(paths,slots,periods,windows)
    compiled=process_time_ns()
    ref=direct_sweep(paths,slots,periods,windows)
    finished=process_time_ns()
    for cell,x in zip(batch,ref,strict=True):
        if not isclose(cell["M3"],x,abs_tol=1e-11):
            raise ArithmeticError("inconsistent direct replay")
        cell["direct"]=x
    return dict(summary,status="conditional",profiles=batch,route_patterns=len(paths),
                cpu_ns={"parse":parsed-start,"all_models":compiled-parsed,"direct_shared_only":finished-compiled})
