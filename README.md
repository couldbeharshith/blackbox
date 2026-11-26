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
