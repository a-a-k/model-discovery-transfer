"""Render the release manifests for the two documented runner footprints."""
import argparse
import os
import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(".run/train-ticket/deployment/kubernetes-manifests/quickstart-k8s/yamls")
SLICE = {f"ts-{name}-service" for name in (
    "gateway auth user verification-code travel travel2 preserve security contacts basic "
    "order order-other seat price route station train config assurance notification"
).split()}


def object_(kind, name, **fields):
    return {"apiVersion": "v1", "kind": kind, "metadata": {"name": name}, **fields}


def service(name, ports):
    return object_("Service", name, spec={"selector": {"app": name}, "ports": [
        {"name": f"p{port}", "port": port} for port in ports]})


def deployment(name, image, env, ports, volumes=(), mounts=(), args=()):
    container = {"name": name, "image": image, "env": [
        {"name": key, "value": value} for key, value in env.items()],
        "ports": [{"containerPort": port} for port in ports], "volumeMounts": list(mounts)}
    if args:
        container["args"] = list(args)
    obj = object_("Deployment", name, spec={"replicas": 1, "strategy": {"type": "Recreate"},
        "selector": {"matchLabels": {"app": name}},
        "template": {"metadata": {"labels": {"app": name}}, "spec": {
            "containers": [container], "volumes": list(volumes)}}})
    obj["apiVersion"] = "apps/v1"
    return obj


def infrastructure():
    db = "tsdb"
    yield object_("PersistentVolumeClaim", db, spec={"accessModes": ["ReadWriteOnce"],
        "resources": {"requests": {"storage": "2Gi"}}})
    yield service(db, [3306])
    yield deployment(db, "mysql:5.7.44", {"MYSQL_DATABASE": "ts", "MYSQL_USER": "ts",
        "MYSQL_PASSWORD": "study-only", "MYSQL_ROOT_PASSWORD": "study-root"}, [3306],
        [{"name": "data", "persistentVolumeClaim": {"claimName": db}}],
        [{"name": "data", "mountPath": "/var/lib/mysql"}],
        ["--max-connections=640", "--innodb-buffer-pool-size=160M"])
    yield service("nacos", [8848, 9848, 9849])
    yield deployment("nacos", "nacos/nacos-server:2.0.1", {"MODE": "standalone",
        "JVM_XMS": "128m", "JVM_XMX": "256m", "JVM_XMN": "64m"}, [8848,9848,9849])
    yield object_("ConfigMap", "nacos", data={"NACOS_ADDRS":"nacos:8848"})
    yield service("rabbitmq", [5672])
    yield deployment("rabbitmq", "codewisdom/rabbitmq:3", {}, [5672])
    yield object_("ConfigMap", "rabbitmq", data={"rabbitmq_host": "rabbitmq"})
    yield object_("ConfigMap", "observation-config", data={"collector.yaml": Path("deploy/collector.yaml").read_text()})
    yield service("skywalking", [11800, 12800, 4317, 4318])
    yield deployment("skywalking", "otel/opentelemetry-collector-contrib:0.139.0", {}, [11800,12800,4317,4318],
        [{"name":"config","configMap":{"name":"observation-config"}},
         {"name":"traces","hostPath":{"path":str(Path(".run/telemetry").resolve()),"type":"Directory"}}],
        [{"name":"config","mountPath":"/study"},{"name":"traces","mountPath":"/observations"}],
        ["--config=/study/collector.yaml"])


def applications(footprint, order_replicas=2):
    apps = [obj for obj in yaml.safe_load_all((ROOT/"sw_deploy.yaml.sample").read_text()) if obj]
    names = {obj["metadata"]["name"] for obj in apps}
    selected = names if footprint == "full" else SLICE
    if selected - names:
        raise ValueError(f"Unknown services: {selected - names}")
    for svc in yaml.safe_load_all((ROOT/"svc.yaml").read_text()):
        if svc and svc["metadata"]["name"] in selected:
            yield svc
    secrets = set()
    for obj in apps:
        name = obj["metadata"]["name"]
        if name not in selected:
            continue
        if name == "ts-order-service":
            obj["spec"]["replicas"] = order_replicas
        c = obj["spec"]["template"]["spec"]["containers"][0]
        for ref in c.get("envFrom", []):
            if "secretRef" in ref:
                key = ref["secretRef"]["name"]
                if key not in secrets:
                    secrets.add(key)
                    prefix = key.removeprefix("ts-").upper().replace("-","_") + "_"
                    yield object_("Secret",key,stringData={prefix+k:v for k,v in
                        {"HOST":"tsdb","PORT":"3306","DATABASE":"ts","USER":"ts","PASSWORD":"study-only"}.items()})
        for entry in c.get("env", []):
            if entry["name"] == "JAVA_TOOL_OPTIONS":
                entry["value"] += " -Xms40m -Xss512k -XX:+UseSerialGC -XX:TieredStopAtLevel=1"
        if os.environ.get("BOOKING_INVESTIGATION")=="yes" and name in ("ts-security-service","ts-preserve-service"):
            arm=os.environ["BOOKING_ARM"]
            variants=("neither","security","preserve","both") if os.getenv("BOOKING_FACTOR")=="yes" else ("stock","bounded")
            if arm not in variants:
                raise ValueError("Unknown booking client")
            base=Path(".run/booking")
            build=json.loads((base/"build.json").read_text())[name]
            jar=base/arm/build["jar"]
            if hashlib.sha256(jar.read_bytes()).hexdigest()!=build[arm]:
                raise ValueError("Unexpected application jar")
            c["image"]=build["image"]
            obj["spec"]["template"]["spec"].setdefault("volumes",[]).append(
                {"name":"study-application","hostPath":{"path":str(jar.resolve()),"type":"File"}})
            c.setdefault("volumeMounts",[]).append({"name":"study-application","mountPath":"/app/"+jar.name,"readOnly":True})
            c["env"].append({"name":"BOOKING_STUDY_ARM","value":arm})
            if os.getenv("BOOKING_REFRESH")=="yes" and name=="ts-preserve-service" and os.environ["PRESERVE_ORDER_MS"]=="2000":
                for entry in c["env"]:
                    if entry["name"]=="JAVA_TOOL_OPTIONS":
                        entry["value"]+=" -Dts-order-service.ribbon.ServerListRefreshInterval=2000"
        c["resources"]={"requests":{"cpu":"35m","memory":"110Mi"},"limits":{"memory":"440Mi"}}
        yield obj


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("part", choices=["infra","apps"])
    parser.add_argument("footprint", choices=["full","slice"])
    parser.add_argument("--order-replicas",type=int,choices=[2,3],default=2)
    args = parser.parse_args()
    items = list(infrastructure() if args.part == "infra" else applications(args.footprint,args.order_replicas))
    print(json.dumps({"apiVersion":"v1","kind":"List","items":items}))
