# AGENTS.md

This file provides guidance to all AI Agents when working with code in this repository.

## Project

BLACKBOX is a local distributed-systems observability and chaos engineering lab. FastAPI services simulate order traffic through HTTP and a Kafka consumer group.

- `frontend/` is the Next.js dashboard. Bun pins its dependencies in `frontend/bun.lock`.
- `services/` contains the gateway, orders producer, and worker.
- `backend/` contains the control API, telemetry queries, infrastructure polling, and SQLite setup. `blackbox/` holds shared Python models and settings.
- `observability/` provisions Collector, Prometheus, Loki, Tempo, and Grafana.
- `simulations/` has the k6 runner. `tests/` and `frontend/e2e/` cover pytest and Playwright.
- `kubernetes/` contains native Kustomize manifests for the kind cluster.

## Commands

```sh
(cd frontend && bun install --frozen-lockfile && bun run build)  # Build the web app.
uv sync --locked                  # Install Python dependencies.
uv run pytest -q -m 'not integration'  # Run local unit tests.
BLACKBOX_INTEGRATION=1 uv run pytest -q -m integration  # Test the running demo stack.
(cd frontend && BLACKBOX_BROWSER_DEMO=1 bun run test:e2e)  # Exercise the dashboard and Grafana.
k6 run simulations/orders.js      # Send bounded load through the gateway.
docker compose up --build -d      # Start the services and Kafka.
docker compose down               # Stop Compose and keep volumes.
./scripts/kind-up.sh              # Build, load, and deploy into kind-blackbox.
```

## Runtime Dependencies

Kafka 3.9.1 runs in single-broker KRaft mode. Orders and worker readiness stays false while the Kafka clients connect. Metrics Server supplies pod resource usage and HPA inputs on kind. The Collector serves Prometheus metrics, sends OTLP logs to Loki, and forwards spans to Tempo. Demo JWT signing uses `BLACKBOX_JWT_SECRET`. Gateway forwarding and fault polling use a matching `BLACKBOX_INTERNAL_KEY` across containers.

## Architecture

1. `gateway.main.issue_token` signs 20-minute demo JWTs. POST `/orders` validates the token and forwards the order to the internal service.
2. `orders.main.accept_order` returns 202 after Kafka acknowledges the event on `blackbox.orders`.
3. `worker.main.consume` processes events in group `blackbox.worker` and commits the next offset after processing.
4. `blackbox.telemetry` passes W3C context through HTTP and Kafka and emits correlated OTLP traces, metrics, and logs.
5. The control API starts bounded traffic against the gateway and saves the traffic profile, experiment history, and the last 20 one-off request receipts.
6. The singleton control deployment owns the SQLite PVC. `backend.database.database` initializes the schema and enables WAL.

### Non-obvious details

- `frontend/app/api/blackbox/[...path]/route.ts` forwards allowlisted same-origin requests to the control API.
- Host ports are 3000 (dashboard), 3001 (Grafana), 8100 (control) and 8101 (gateway). Container HTTP ports are 8000.
- `backend.telemetry_api` keeps the PromQL catalog and normalizes Loki and Tempo responses for the frontend.
- In demo mode, services poll `/internal/faults/{target}` every 750 ms and enforce an absolute expiration even if control is unavailable.
- `backend.experiments.Experiments.tick` samples Prometheus every five seconds during runs and compares recovery to the baseline.
- `scripts/kind-up.sh` applies observability ConfigMaps from `observability/`. Pod deletion RBAC is opt-in and limited to the `blackbox` namespace.
- Kafka uses three partitions. Orders and worker autoscalers cap at three replicas.

## Misc

For the initial BLACKBOX build, the user authorized milestone commits and pushes to `main`. This exception ends when the initial build is handed off.

## General Working Rules (User Preferences)

- **Ignore `./temp/` completely.** Never read from it. It is the User's scratchpad.
- **Never `git commit` or `git push`.** The User reviews and commits by hand. `git pull` is fine.
- **Keep it simple.** Treat this as a hobby project unless told it is production. Don't overengineer.
- **No tests** unless the user asks. You may ask before a coding session starts.
- **Minimal comments.** Use descriptive names so the code explains itself.
- **Docs:** don't write a new `.md` per change. Ask first. If yes, update an existing `.md` or this file.
- **Python:** use `uv`, not pip, unless the project already uses pip. Keep `pyproject.toml` complete and current.
- **JS/TS:** use Bun for packages and scripts. Prefer TS over JS unless told otherwise.
- **New frontends:** latest Next.js unless told otherwise. **New backend APIs:** FastAPI.
- **Repo layout:** prefer a monorepo unless told otherwise.
- **CLI scaffolding (`bunx`/`npx`, etc.):** pass every option as flags so nothing prompts interactively. Ask the user about choices first if needed.
- **Docker:** use multi-stage builds and small base images. Multiple containers → Dockerfiles plus a `docker-compose.yml`.
- **Stop servers after verification.**. If you start a continious running server process for verification, **STOP IT** after use. Do NOT keep ports occupied and running things. User may run other apps which can cause port conflicts.
- Keep `.gitignore` and `.env.example` in sync with changes.
- Use `./agent_temp` (gitignored) as a personal scratchpad for yourself or temp scripts/ data etc.
