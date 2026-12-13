#!/usr/bin/env bash
set -euo pipefail
[[ $GITHUB_ACTIONS == true ]]
cd .run/reference
case "$1" in
  deathstar) src=delimitrou/DeathStarBench; rev=6ecb09706140f8730b5385c08f1386c654c3c526
    profile=deathstarbench_social_network; file=socialNetwork/docker-compose.yml;;
  otel) src=open-telemetry/opentelemetry-demo; rev=8c47d47c9ac27710d2b2a153bcd53e483bffe66d
    profile=opentelemetry_demo; file=compose.yaml;;
  petclinic) src=spring-petclinic/spring-petclinic-microservices; rev=3858f9c630cf989bb6809a86edf47c2be78dc9f1;;
  *) exit 2;;
esac
git init -q upstream
git -C upstream fetch -q --depth=1 "https://github.com/$src.git" "$rev"
git -C upstream checkout -q --detach FETCH_HEAD
[[ $(git -C upstream rev-parse HEAD) == "$rev" ]]
python -m pip install -q -r requirements.txt
python -m pip install -q --no-deps -e .
if [[ $1 == petclinic ]]; then
  curl -fsSL --retry 3 'https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.20.1%2B1/OpenJDK17U-jdk_x64_linux_hotspot_17.0.20.1_1.tar.gz' -o jdk.tar.gz
  echo '3808d1d15e3ec6bd5b84057fb5d84c33d8a1536a258146bcea2e603fc726e08e  jdk.tar.gz' | sha256sum -c -
  mkdir jdk
  tar xzf jdk.tar.gz --strip-components 1 -C jdk
  export JAVA_HOME="$PWD/jdk"
  export PATH="$JAVA_HOME/bin:$PATH"
  mvn -version
  python -m telemetry_availability.petclinic_runtime_v3 build --source upstream --out bundle || {
    tail -55 bundle/logs/maven-build.log
    exit 1
  }
  exit
fi
out=workflow-results/acquisition
mkdir -p "$out"
export DEMO_VERSION=3.0.0 LOCUST_AUTOSTART=false
args=()
if [[ $1 == otel ]]; then
  export OTEL_COLLECTOR_CONFIG_EXTRAS="$PWD/configs/live/otel-pilot-collector-extra.yml"
  docker compose --env-file upstream/.env -f "upstream/$file" config --format json > "$out/rendered.json"
  args=(--telemetry-output-directory "$PWD/$out")
else
  docker compose -f "upstream/$file" config --format json > "$out/rendered.json"
fi
python -m telemetry_availability pin-live-compose --config configs/m7_runtime_pilot.yaml --profile "$profile" --input "$out/rendered.json" --out "$out/base.json" --audit "$out/base-audit.json" "${args[@]}"
python -m telemetry_availability prepare-placement-compose --config configs/m7b_placement_pilot.yaml --profile "$profile" --placement split --input "$out/base.json" --base-audit "$out/base-audit.json" --out "$out/pinned-compose.json" --audit "$out/image-lock-audit.json" --haproxy "$out/haproxy.cfg"
if [[ ${PROFILE:-regular} == deadline ]]; then
  grep -q 'inter 500ms fall 1' "$out/haproxy.cfg"
  sed -i 's/inter 500ms fall 1/inter 2000ms fall 1/g' "$out/haproxy.cfg"
fi
for wait in 5 15 45 0; do
  if docker compose -f "$out/pinned-compose.json" pull --quiet; then break; fi
  [[ $wait != 0 ]] || exit 1
  sleep "$wait"
done
docker compose -f "$out/pinned-compose.json" up -d --no-build --wait --wait-timeout 360
