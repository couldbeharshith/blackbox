#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

cluster=blackbox
context=kind-blackbox
if ! kind get clusters | grep -qx "$cluster"; then
  kind create cluster --name "$cluster" --image kindest/node:v1.33.1 --wait 120s
fi

docker build --tag blackbox-python:local .
docker build --tag blackbox-frontend:local frontend
kind load docker-image --name "$cluster" blackbox-python:local blackbox-frontend:local
kubectl --context "$context" apply -f kubernetes/namespace.yaml
k() { kubectl --context "$context" -n blackbox "$@"; }
configure() {
  k create configmap "$1" --from-file="$2" --dry-run=client -o yaml | k apply -f -
}
configure otel-collector-config observability/otel-collector
configure prometheus-config observability/prometheus
configure loki-config observability/loki
configure tempo-config observability/tempo
configure grafana-sources observability/grafana/provisioning/datasources
configure grafana-providers observability/grafana/provisioning/dashboards
configure grafana-dashboards observability/grafana/dashboards
kubectl --context "$context" apply -k kubernetes
demo="${BLACKBOX_DEMO:-false}"
restart="${BLACKBOX_POD_RESTART:-false}"
if [[ "$demo" == true && "$restart" == true ]]; then
  k apply -f kubernetes/optional/pod-restart.yaml
else
  k delete -f kubernetes/optional/pod-restart.yaml --ignore-not-found
fi
k set env deployment/control deployment/gateway deployment/orders deployment/worker "BLACKBOX_DEMO=$demo"
k set env deployment/control "BLACKBOX_POD_RESTART=$restart" "BLACKBOX_TRAFFIC_PROFILE=${BLACKBOX_TRAFFIC_PROFILE:-off}"
kubectl --context "$context" apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
kubectl --context "$context" -n kube-system patch deployment metrics-server --type=json \
  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl --context "$context" -n blackbox rollout restart deploy/frontend deploy/control deploy/gateway deploy/orders deploy/worker deploy/otel-collector deploy/prometheus deploy/loki deploy/tempo deploy/grafana
kubectl --context "$context" -n blackbox wait --for=condition=available --timeout=240s deployment --all
