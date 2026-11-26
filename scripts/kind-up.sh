#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

cluster=blackbox
context=kind-blackbox
if ! kind get clusters | grep -qx "$cluster"; then
  kind create cluster --name "$cluster" --image kindest/node:v1.33.1 --wait 120s
fi

docker build --tag blackbox-python:local .
kind load docker-image --name "$cluster" blackbox-python:local
kubectl --context "$context" apply -k kubernetes
kubectl --context "$context" apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
kubectl --context "$context" -n kube-system patch deployment metrics-server --type=json \
  -p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl --context "$context" -n blackbox rollout restart deploy/control deploy/gateway deploy/orders deploy/worker
kubectl --context "$context" -n blackbox wait --for=condition=available --timeout=240s deployment --all
