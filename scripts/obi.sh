#!/usr/bin/env bash
source "$(dirname "$0")/common.sh"
mkdir -p .run/obi
chmod 777 .run/obi
image='otel/ebpf-instrument:v0.15.2@sha256:101b5c773ac84545cac007ce3dbaf38bfb0e7091f26e813c08d649f35dca253e'
sed 's/0.0.0.0:4318/0.0.0.0:14318/g; s/0.0.0.0:4317/0.0.0.0:14317/g; s/0.0.0.0:9411/0.0.0.0:19411/g; s/0.0.0.0:11800/0.0.0.0:21800/g; s/0.0.0.0:12800/0.0.0.0:22800/g' deploy/collector.yaml > .run/obi-collector.yaml
docker run -d --name transfer-obi-export --network host --user 0:0 -v "$ROOT/.run/obi:/observations" -v "$ROOT/.run/obi-collector.yaml:/etc/collect.yaml:ro" otel/opentelemetry-collector-contrib:0.139.0 --config=/etc/collect.yaml >/dev/null
python - "$1" <<'PY'
import sys,yaml
from pathlib import Path
if sys.argv[1]=="fineract":
    rules=[{"name":"fineract","open_ports":"8080","exe_path":"*java"}]
else:
    docs=yaml.safe_load_all(Path(".run/train-ticket/deployment/kubernetes-manifests/quickstart-k8s/yamls/sw_deploy.yaml.sample").read_text())
    rules=[{"name":d["metadata"]["name"],"open_ports":str(d["spec"]["template"]["spec"]["containers"][0]["ports"][0]["containerPort"])} for d in docs if d and d["metadata"]["name"].endswith("-service")]
config={"discovery":{"instrument":rules,"exclude_otel_instrumented_services":False},
        "javaagent":{"enabled":False},"ebpf":{"context_propagation":"all","track_request_headers":True},
        "routes":{"unmatched":"path"},"otel_traces_export":{"endpoint":"http://127.0.0.1:14318/v1/traces","protocol":"http/protobuf"}}
Path(".run/obi.yaml").write_text(yaml.safe_dump(config))
PY
docker run -d --name transfer-obi --privileged --pid=host --network=host -v /sys:/sys -v /proc:/host/proc:ro -v /var/run/docker.sock:/var/run/docker.sock -v "$ROOT/.run/obi.yaml:/config.yaml:ro" -e OTEL_EBPF_CONFIG_PATH=/config.yaml "$image" >/dev/null
sleep 8
[[ $(docker inspect -f '{{.State.Running}}' transfer-obi) == true ]]
