"""Check the adapter against the packaged CLIs, using a wholly artificial trace."""
from unittest.mock import patch

from study.live import require_actions
from study.model import build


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


if __name__=="__main__":
    main()
