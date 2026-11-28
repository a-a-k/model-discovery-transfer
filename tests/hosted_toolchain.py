"""Check the adapter against the packaged CLIs, using a wholly artificial trace."""
from unittest.mock import patch
from pathlib import Path

from study.live import require_actions
from study.model import binary,build
from study.context import observed_union
from study import combined_model
from test_combined_model import fineract_group, fineract_inventory


def check_context_union():
    gateway,travel,basic=("ts-"+s+"-service" for s in ("gateway","travel","basic"))
    def group(label,number,services,parents):
        tid=f"{number:032x}"
        rows=[]
        for i,(service,parent) in enumerate(zip(services,parents),start=1):
            route="/api/v1/travelservice/trips/left" if service==gateway else "/dependency"
            rows.append({"trace_id":tid,"span_id":f"{i:016x}","parent_span_id":f"{parent:016x}" if parent else "",
                         "service":service,"name":"POST "+route,"kind":"server","attributes":{"http.route":route,"http.request.method":"POST"},
                         "start_time":"2025-01-01T00:00:00Z","end_time":"2025-01-01T00:00:01Z"})
        return {"source":label,"op":"search","spans":rows}
    # The native service identities are present. Only the independent joint capture contains travel -> basic.
    data=[group("native",11,[gateway,travel],[0,1]),group("native",12,[gateway,basic],[0,99]),
          group("obi",13,[travel,basic],[0,1])]
    result=observed_union(Path("evidence/context-smoke"),"search",data,binary)
    if result is None or not result[0]["added_edge_ids"]:
        raise AssertionError("Published graph union did not restore a separately observed server edge")


def check_combined_fixed_slots():
    counts = {"fineract": 2, "gateway": 1, "db": 1}
    docs = [("compose.yaml", {"services": {service: {"image": "synthetic", "deploy": {"replicas": count}}
                                          for service, count in counts.items()}})]
    traces = [fineract_group(op) for op in ("read-account", "deposit")]
    with patch.object(combined_model, "runtime_inventory", return_value=docs):
        result = combined_model.acquire("fineract", 16, 2, fineract_inventory(), traces, None)
    for op, methods in result["operations"].items():
        pbs = methods["pbs"]
        if any(record["status"] != "forecast" for record in pbs.values()):
            raise AssertionError(result["diagnostics"]["provenance"][op])
        assert pbs["healthy"]["availability"] == 1
        assert pbs["withdraw"]["availability"] == 1
        assert abs(pbs["k1"]["availability"]-.5) < .02
        assert pbs["k2"]["availability"] == 0
        assert methods["graph_exact"]["k1"]["availability"] == .5


def main():
    require_actions()
    inventory=[("compose.yaml",{"services":{"fineract":{"image":"synthetic", "deploy":{"replicas":2}}}})]
    spans=[{"trace_id":"12345678901234567890123456789012","span_id":"1234567890123456",
        "parent_span_id":"","service":"fineract","name":"GET /fineract-provider/api/v1/savingsaccounts/{id}",
        "kind":"server","attributes":{"http.route":"/fineract-provider/api/v1/savingsaccounts/{id}",
        "http.request.method":"GET"},"start_time":"2025-01-01T00:00:00Z","end_time":"2025-01-01T00:00:02Z"},
        {"trace_id":"12345678901234567890123456789012","span_id":"2234567890123456",
        "parent_span_id":"1234567890123456","service":"fineract","name":"database operation","kind":"client",
        "attributes":{"db.system":"postgresql"},"start_time":"2025-01-01T00:00:00Z","end_time":"2025-01-01T00:00:01Z"}]
    with patch("study.model.inventory",return_value=inventory):
        result=build("fineract",10,"artificial",[{"op":"read-account","source":"artificial","spans":spans}],
                     {"normal":1.0,"elevated":0.8})
    issued=result["read-account"]
    if issued["status"]!="forecast":
        raise AssertionError(issued)
    assert issued["values"]["normal"]["delta"]==0
    assert abs(issued["values"]["elevated"]["delta"]-160)<15
    assert result["deposit"]["status"]=="unavailable"
    check_context_union()
    check_combined_fixed_slots()


if __name__=="__main__":
    main()
