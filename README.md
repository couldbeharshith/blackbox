# BLACKBOX

BLACKBOX is a local distributed-systems observability and chaos engineering lab. It follows simulated orders through real FastAPI services and Kafka, exposes the signals in Grafana and a Next.js dashboard, and records how the system responds to bounded faults.

![BLACKBOX landing page with a captured order waterfall](docs/media/landing.png)

[Overview](docs/media/overview.png) · [Topology](docs/media/topology.png) · [Chaos Lab](docs/media/chaos.png) · [Distributed trace](docs/media/trace.png) · [Experiment history](docs/media/history.png) · [Infrastructure](docs/media/infrastructure.png) · [Mobile](docs/media/mobile.png) · [Grafana](docs/media/grafana.png) · [Video walkthrough](docs/media/demo.mp4)

## Run with Docker Compose

Requires Docker with Compose v2. Start the stack from the repository root.

```sh
docker compose up --build -d
```

| Service | Address |
| --- | --- |
| Dashboard | [localhost:3000](http://localhost:3000) |
| Grafana | [localhost:3001](http://localhost:3001) |
| Prometheus | [localhost:9090](http://localhost:9090) |
| Control API | [localhost:8100/docs](http://localhost:8100/docs) |
| API Gateway | [localhost:8101/docs](http://localhost:8101/docs) |

Use **Send demo order** in Overview to create an order and open its trace. The landing waterfall populates after Tempo receives a trace containing the gateway, orders, and worker spans.

Enable the Chaos Lab and steady traffic in the local demo environment.

```sh
BLACKBOX_DEMO=true BLACKBOX_TRAFFIC_PROFILE=steady docker compose up --build -d
docker compose logs --tail=30 gateway orders worker otel-collector
```

The traffic selection is stored in SQLite. The UI can switch between Off, Steady, Bursty, and High concurrency. Use `docker compose down` to stop the stack and retain its data volumes.

## Run on kind

Requires Docker, kind 0.29+, and kubectl. The script creates the `blackbox` cluster, builds and loads both app images, and deploys the complete stack and Metrics Server. The control API runs as a singleton with a PVC for SQLite.

```sh
BLACKBOX_DEMO=true BLACKBOX_TRAFFIC_PROFILE=steady ./scripts/kind-up.sh
kubectl --context kind-blackbox -n blackbox get pods,hpa
```

Run the port forwards in separate terminals.

```sh
kubectl --context kind-blackbox -n blackbox port-forward svc/frontend 3000:3000
kubectl --context kind-blackbox -n blackbox port-forward svc/grafana 3001:3000
```

For API integration tests in kind, also forward `svc/control 8100:8000` and `svc/gateway 8101:8000` in the same namespace. Orders and worker can scale from one to three replicas based on CPU. The Infrastructure page reads pod readiness and restarts using a namespace-scoped service account and reads resource usage from Metrics Server.

To opt in to **Pod restart**, use `BLACKBOX_DEMO=true BLACKBOX_POD_RESTART=true ./scripts/kind-up.sh`. Select a ready gateway, orders, or worker pod. The controller sends one deletion with a UID precondition and waits for the deployment to replace it. Run the script without the restart opt-in to remove this permission.

Stop the port forwards and run `kind delete cluster --name blackbox` to remove the dedicated cluster and its local data.

## Architecture

```mermaid
flowchart LR
    Dashboard --> Control["Control API"]
    Control --> SQLite[("SQLite")]
    Control --> Gateway["API Gateway"]
    Gateway --> Orders["Order Service"]
    Orders --> Kafka[("Kafka · KRaft")]
    Kafka --> Worker["Worker"]
    Gateway & Orders & Worker & Control -->|OTLP/HTTP| Collector["OpenTelemetry Collector"]
    Prometheus -->|scrape| Collector
    Collector -->|OTLP/HTTP| Loki
    Collector -->|OTLP/gRPC| Tempo
    Control -->|read APIs| Prometheus & Loki & Tempo
    Grafana --> Prometheus & Loki & Tempo
```

- **Gateway** issues 20-minute demo JWTs for `operator` and `observer` using the password `blackbox-demo`. It validates each order and forwards it over HTTP.
- **Orders** acknowledges an order after Kafka accepts its event on `blackbox.orders`. The topic has three partitions.
- **Worker** consumes in `blackbox.worker`, retries fulfillment up to three times, and commits the message offset after a terminal outcome. The consumer samples committed offsets and partition ends for lag.
- **Control** sends bounded traffic to the gateway, polls service and Kubernetes health, queries telemetry, and owns SQLite, including the last 20 one-off request receipts. The dashboard proxies a fixed set of control routes through Next.js.

OpenTelemetry instruments FastAPI and the gateway’s HTTP client. Orders injects W3C Trace Context into Kafka headers while the publish span is active. Worker consumption restores that context, so the HTTP and Kafka spans share one trace. The gateway returns the trace ID in `X-Blackbox-Trace`. Logs carry the same trace and span IDs.

Grafana provisions Prometheus, Loki, and Tempo, including log-to-trace and trace-to-log links. Four dashboards load automatically.

- [Service Overview](http://localhost:3001/d/blackbox-services) shows rates, errors, percentiles, in-flight requests, and a histogram.
- [Kubernetes Infrastructure](http://localhost:3001/d/blackbox-infrastructure) shows pod readiness, container restarts, resource use, and scrape health.
- [Kafka & Worker Performance](http://localhost:3001/d/blackbox-kafka) shows producer and worker throughput, lag, processing percentiles, and retries.
- [Chaos Experiment Monitoring](http://localhost:3001/d/blackbox-chaos) shows fault applications, outcomes, latency, errors, readiness, and lag.

## Experiments

| Fault | Targets | What to observe |
| --- | --- | --- |
| Latency injection | Gateway, orders, worker | Order p95 or worker processing p95 |
| Error injection | Gateway, orders | HTTP 500 responses and matching spans and logs |
| CPU stress | Gateway, orders, worker | Process CPU and latency |
| Kafka slowdown | Worker | Processing latency and consumer backlog |
| Service failure | Gateway, orders, worker | Readiness and downstream failures or backlog |
| Pod restart | Gateway, orders, worker on opted-in kind | Pod replacement and time to readiness |

For a first run, select **Steady** traffic. In Chaos Lab choose **Latency injection** on **Order Service**, leave the severity at 50, and set the duration to 30 seconds. The service adds one second to each order. Watch p95 rise, then use Experiment History to compare baseline, peak, and recovery. Services stop applying expired faults even if control goes offline.

## Tests and captures

Requires Python 3.12+, uv, Bun 1.4.5, and k6 for load tests. Run the live tests against a healthy opt-in demo stack.

```sh
uv sync --locked
uv run pytest -q -m 'not integration'
BLACKBOX_INTEGRATION=1 uv run pytest -q -m integration
BLACKBOX_LOAD_PROFILE=bursty BLACKBOX_LOAD_VUS=4 BLACKBOX_LOAD_SECONDS=15 k6 run simulations/orders.js
```

Use `BLACKBOX_K8S_RESTART_TEST=1` with the live pytest command only in the opted-in kind cluster. The test replaces one ready orders pod and waits for recovery.

```sh
cd frontend
bun install --frozen-lockfile
bun run typecheck
bun run build
bun x playwright install chromium
BLACKBOX_BROWSER_DEMO=1 bun run test:e2e
```

Set `BLACKBOX_CAPTURE_DIR=../docs/media` when running Playwright to save screenshots. After a completed latency experiment, `bun run record:demo` records the live flow into `docs/media/demo.webm`. Use `BLACKBOX_CHROMIUM` for an existing Chromium executable and `BLACKBOX_BROWSER_URL` for an alternate frontend address. Run the experimental pytest and Playwright suites in sequence because they control the same demo stack.

## Verification results

- 20 unit tests, six live API integration tests, and five Playwright tests passed. The live tests used the pinned services as local processes and exercised the Kafka flow, trace and log correlation, all five application-level faults, and recovery history.
- The steady, bursty, and concurrent k6 profiles passed. Both app images built and served a request in individual Docker smoke tests.
- The Compose configuration and all 33 Kubernetes resources passed validation. The live kind pod replacement test was skipped because the verification environment could not start the cluster.

## Known limitations

- The system uses a single Kafka broker, SQLite writer, and instances of the telemetry storage services. The kind telemetry volumes are ephemeral.
- Demo credentials and opt-in fault controls are for a local environment. Compose publishes its ports on loopback.
- Worker delivery is at least once. A crash between fulfillment and offset commit can replay the event.
- Prometheus uses five-second scrapes and recovery uses recent metric windows. Brief faults can have too few samples for a reported recovery time. Concurrent experiments on different targets can affect shared signals.
- The verification environment’s rootless Docker storage ran out of space during full-stack Compose startup. Its lack of cgroup delegation blocked kind startup.

[MIT license](LICENSE)
