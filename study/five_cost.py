"""Matched CPU diagnostics. These cannot establish end-to-end savings by themselves."""
from collections import Counter
from math import isclose
from time import process_time
from timeit import Timer
from .five_model import INTERVAL, DEADLINE, OPS, SLOTS, WINDOW, route, shared_area, thresholds


def batch(paths,slots):
    # Same M3 threshold compression, limited to the common-phase question.
    families=Counter()
    for calls,n in paths.items():
        for clients in thresholds(calls,"M3").values():
            families[tuple(sorted(clients.values()))]+=n
    norm=sum(paths.values())*len(slots)
    def query(period,windows):
        return [sum(n*shared_area(key[0],period,w) for key,n in families.items())/norm for w in windows]
    return query


def cached_direct(paths,slots):
    # No per-client state is needed for a single common refresh.
    hits=Counter()
    for calls,n in paths.items():
        seen=set()
        for call in calls:
            if call.slot in seen:
                continue
            hits[call.offset]+=n
            seen.add(call.slot)
            if len(seen)==len(slots):
                break
    norm=sum(paths.values())*len(slots)
    def query(period,windows):
        return [sum(n*shared_area(d,period,w) for d,n in hits.items())/norm for w in windows]
    return query


def cpu(fn):
    n,elapsed=Timer(fn,timer=process_time).autorange()
    return elapsed/n,n


def benchmark(data,prediction):
    system=data["system"]
    def parse():
        return {op:Counter(route(r,SLOTS[system]) for r in data["rows"] if r["op"]==op and
                           r["complete"] and r["ok"] is not False) for op in OPS[system]}
    paths=parse()
    periods=(INTERVAL[system],DEADLINE)
    windows=(DEADLINE,WINDOW[system])
    def compile_all(compiler):
        return {op:compiler(load,SLOTS[system]) for op,load in paths.items()}
    def evaluate(queries,period):
        return {op:query(period,windows) for op,query in queries.items()}
    shared,count=cpu(parse)
    yield dict(system=system,method="both",phase="parse_shared_routes",seconds=shared,loops=count)
    for method,compiler in (("M3",batch),("direct",cached_direct)):
        queries=compile_all(compiler)
        for p in periods:
            for op,values in evaluate(queries,p).items():
                cells=prediction["operations"][op]["profiles"]
                for w,x in zip(windows,values,strict=True):
                    y,=[c[method] for c in cells if (c["period_ms"],c["window_ms"])==(p,w)]
                    if not isclose(x,y,abs_tol=1e-11):
                        raise ValueError("Benchmark diverged from sealed forecast")
        for phase,fn in (("compile_and_first",lambda:evaluate(compile_all(compiler),periods[0])),
                         ("changed_cached",lambda:evaluate(queries,periods[1]))):
            seconds,count=cpu(fn)
            yield dict(system=system,method=method,phase=phase,seconds=seconds,loops=count)
