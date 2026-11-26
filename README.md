# BLACKBOX

BLACKBOX is a local lab for observing distributed systems under load and controlled failure. It uses simulated orders and demo users to expose real HTTP, Kafka, and Kubernetes behavior.

```mermaid
flowchart LR
    Client --> Gateway
    Gateway --> Orders
    Orders --> Kafka
    Kafka --> Worker
    Control --> SQLite
```

## Run the services

Install Docker with Compose v2. From the repository root:

```sh
docker compose up --build -d
curl -fsS http://localhost:8101/readyz
curl -fsS http://localhost:8100/readyz
docker compose down
```

The gateway uses port 8101 and the SQLite-backed control API uses 8100. Compose keeps Kafka and SQLite data in named volumes.

Install Docker, kind, and kubectl for the Kubernetes path. The script uses a dedicated `blackbox` cluster and installs Metrics Server for the order and worker autoscalers.

```sh
./scripts/kind-up.sh
kubectl --context kind-blackbox -n blackbox get pods,hpa
kind delete cluster --name blackbox
```

## Telemetry

The services emit OTLP over HTTP to the Collector. Prometheus scrapes the Collector, Loki ingests OTLP logs, and Tempo receives spans over OTLP/gRPC. Grafana is available at [localhost:3001](http://localhost:3001). The gateway returns the request's trace ID in `X-Blackbox-Trace`.

HTTP uses W3C Trace Context. Orders injects the publish span into the Kafka message headers and the worker restores it as the parent context when consuming the message.

## Dashboard

Open [localhost:3000](http://localhost:3000) after Compose starts. The landing page shows the latest completed order trace. The dashboard reads real Prometheus, Loki, and Tempo data through the control API.

For kind, forward the dashboard and Grafana ports in two terminals:

```sh
kubectl --context kind-blackbox -n blackbox port-forward svc/frontend 3000:3000
kubectl --context kind-blackbox -n blackbox port-forward svc/grafana 3001:3000
```

## Run a fault

Opt in with `BLACKBOX_DEMO=true BLACKBOX_TRAFFIC_PROFILE=steady docker compose up --build -d`. Open Chaos Lab, choose **Latency injection** for **Order Service**, and run it for 30 seconds. The gateway and orders latency charts show the change. Experiment History captures baseline, peak, and recovery measurements.

For the pod restart experiment, opt in with `BLACKBOX_DEMO=true BLACKBOX_POD_RESTART=true ./scripts/kind-up.sh`. The controller only accepts a ready gateway, order, or worker pod in the `blackbox` namespace. It uses a Kubernetes UID precondition and waits for the deployment to replace the pod.
