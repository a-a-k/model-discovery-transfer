"""Check the adapter against the packaged CLIs, using a wholly artificial trace."""
from unittest.mock import patch
from pathlib import Path

from study.live import require_actions
from study.model import binary,build
from study.context import observed_union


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


if __name__=="__main__":
    main()
