import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, Header, HTTPException, Request
from opentelemetry.metrics import Observation
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.database import ExperimentRecord
from backend.infrastructure import NAMESPACE
from backend.telemetry_api import instant
from blackbox.config import DEMO, POD_RESTART, SERVICES
from blackbox.faults import internal_authorized

logger = logging.getLogger(__name__)
router = APIRouter()
Target = Literal["gateway", "orders", "worker"]
Kind = Literal["latency", "error", "cpu", "kafka_slowdown", "service_failure", "pod_restart"]
RUNNING = ("active", "recovering")
TARGETS = {
    "latency": SERVICES, "error": ("gateway", "orders"), "cpu": SERVICES, "kafka_slowdown": ("worker",),
    "service_failure": SERVICES, "pod_restart": SERVICES,
}
COMPARE = {"latency": "p95_ms", "error": "errors_pct", "cpu": "cpu", "kafka_slowdown": "lag"}
RECOVERY_TIMEOUT = 90


class StartExperiment(BaseModel):
    kind: Kind
    target: Target
    severity: int = Field(default=50, ge=1, le=100, strict=True)
    duration: int = Field(default=30, ge=5, le=180, strict=True)
    pod: str | None = Field(default=None, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]*$")


def experiment_queries(target):
    labels = f'service="{target}"'
    seconds = "25s"
    buckets = (f'blackbox_worker_duration_seconds_bucket{{{labels}}}' if target == "worker"
               else f'blackbox_http_duration_seconds_bucket{{{labels},route="/orders"}}')
    http = f'blackbox_http_requests_total{{{labels},route="/orders"}}'
    errors = f'blackbox_http_requests_total{{{labels},route="/orders",status=~"5.."}}'
    total_rate = f'sum(rate({http}[{seconds}]))'
    failed_rate = f'sum(rate({errors}[{seconds}]))'
    return {
        "p95_ms": f'1000 * histogram_quantile(0.95, sum by(le) (rate({buckets}[{seconds}])))',
        "errors_pct": f'100 * ({failed_rate} or 0 * ({total_rate})) / clamp_min({total_rate}, 0.001)',
        "cpu": f'sum(blackbox_process_cpu_cores{{{labels}}})',
        "lag": 'sum(blackbox_kafka_consumer_lag)',
    }


class Experiments:
    def __init__(self, client, sessions, infra, telemetry):
        self.client = client
        self.sessions = sessions
        self.infra = infra
        self.lock = asyncio.Lock()
        self.pod_restart = bool(DEMO and POD_RESTART and infra.kube)
        self.finished = telemetry.meter.create_counter("blackbox_experiments_finished")
        self.active_targets = self.active()

        telemetry.meter.create_observable_gauge("blackbox_experiments_active", [
            lambda _: [Observation(len(self.active_targets), {"service": "control"})],
        ])

    def list(self):
        with self.sessions() as session:
            return [row.data for row in session.scalars(select(ExperimentRecord)
                    .order_by(ExperimentRecord.started_at.desc()).limit(100))]

    def active(self):
        with self.sessions() as session:
            return [row.data for row in session.scalars(select(ExperimentRecord)
                    .where(ExperimentRecord.status.in_(RUNNING)))]

    def save(self, data):
        with self.sessions() as session:
            session.merge(ExperimentRecord(
                id=data["id"], started_at=datetime.fromtimestamp(data["started_at"], timezone.utc).isoformat(),
                status=data["status"], data=data,
            ))
            session.commit()
        self.active_targets = self.active()

    def get(self, id):
        with self.sessions() as session:
            row = session.get(ExperimentRecord, id)
            return row.data if row else None

    def state(self):
        return {"enabled": DEMO, "pod_restart": self.pod_restart, "targets": TARGETS, "entries": self.list(),
                "active_count": sum(row["status"] == "active" for row in self.active_targets)}

    def faults(self, target):
        if not DEMO:
            return []
        now = time.time()
        return [{"id": row["id"], "kind": row["kind"], "severity": row["severity"], "expires": row["expires"]}
                for row in self.active_targets if row["target"] == target and row["status"] == "active"
                and row["expires"] > now and row["kind"] != "pod_restart"]

    async def measure(self, target):
        queries = experiment_queries(target)

        async def query(text):
            try:
                result = await instant(self.client, text)
                return result.get("value")
            except HTTPException:
                return None

        values = await asyncio.gather(*(query(text) for text in queries.values()))
        ready = next((item["ready"] for item in self.infra.snapshot["services"] if item["name"] == target), None)
        return {**dict(zip(queries, values)), "ready": ready, "time": time.time()}

    @staticmethod
    def event(data, message):
        data["events"] = [*data["events"], {"time": time.time(), "message": message}]
        logger.info(message, extra={"experiment_id": data["id"], "fault": data["kind"]})

    async def start(self, payload):
        if not DEMO:
            raise HTTPException(403, "Set BLACKBOX_DEMO=true to enable experiments")
        if payload.target not in TARGETS[payload.kind]:
            raise HTTPException(422, "This fault does not support the selected service")
        if payload.kind == "pod_restart" and not self.pod_restart:
            raise HTTPException(403, "Pod restart requires a kind deployment with explicit opt-in")
        baseline = await self.measure(payload.target)
        async with self.lock:
            if any(row["target"] == payload.target for row in self.active_targets):
                raise HTTPException(409, "This service already has an active or recovering experiment")
            pod = None
            if payload.kind == "pod_restart":
                pod = next((row for row in self.infra.snapshot["pods"]
                            if row["name"] == payload.pod and row["service"] == payload.target and row["ready"]), None)
                if pod is None:
                    raise HTTPException(422, "Select a ready pod belonging to the target service")
            now = time.time()
            data = {**payload.model_dump(), "id": str(uuid4()), "started_at": now, "expires": now + payload.duration,
                    "status": "active", "events": [], "baseline": baseline, "peak": None, "after": None,
                    "ended_at": None, "recovery_seconds": None, "outcome": None, "last_sample": now,
                    "pod_uid": pod["uid"] if pod else None}
            self.event(data, "Experiment started")
            self.save(data)
            if pod:
                await self.restart_pod(data, pod)
            return data

    async def restart_pod(self, data, pod):
        try:
            await self.infra.kube_request("DELETE", f"/api/v1/namespaces/{NAMESPACE}/pods/{pod['name']}", json={
                "apiVersion": "v1", "kind": "DeleteOptions", "preconditions": {"uid": pod["uid"]},
            })
        except httpx.HTTPError as exc:
            data.update(status="complete", ended_at=time.time(), outcome="pod_request_failed")
            self.event(data, "Kubernetes did not accept the pod deletion")
            self.save(data)
            raise HTTPException(502, "Kubernetes did not accept the pod restart") from exc
        self.event(data, "Pod deletion accepted by Kubernetes")
        self.recover(data, "Waiting for the deployment to replace the pod")

    def recover(self, data, message):
        data.update(status="recovering", ended_at=time.time())
        self.event(data, message)
        self.save(data)

    async def stop(self, id):
        async with self.lock:
            data = self.get(id)
            if data is None:
                raise HTTPException(404, "Experiment not found")
            if data["status"] == "active":
                self.recover(data, "Stopped by the operator")
            return data

    @staticmethod
    def observe_peak(data, measure):
        if data["peak"] is None:
            return measure
        peak = data["peak"].copy()
        for key in ("p95_ms", "errors_pct", "lag", "cpu"):
            if measure[key] is not None:
                peak[key] = max(peak[key], measure[key]) if peak[key] is not None else measure[key]
        if measure["ready"] is False or peak["ready"] is None:
            peak["ready"] = measure["ready"]
        peak["time"] = measure["time"]
        return peak

    def recovered(self, data, after):
        kind, baseline = data["kind"], data["baseline"]
        if kind == "service_failure":
            return after["ready"] if baseline["ready"] else None
        if kind == "pod_restart":
            pods = [row for row in self.infra.snapshot["pods"] if row["service"] == data["target"]]
            replicas = next((row["desired"] for row in self.infra.snapshot["deployments"] if row["name"] == data["target"]), 1)
            return (not any(row["uid"] == data["pod_uid"] for row in pods) and
                    sum(row["ready"] for row in pods) >= replicas)
        key = COMPARE[kind]
        if baseline[key] is None or after[key] is None:
            return None
        tolerance = {"p95_ms": 40, "errors_pct": 1, "lag": 3, "cpu": 0.03}[key]
        return after[key] <= max(baseline[key] * 1.25, baseline[key] + tolerance)

    async def tick(self, row):
        now = time.time()
        if row["status"] == "active" and (not DEMO or row["expires"] <= now):
            async with self.lock:
                current = self.get(row["id"])
                if current["status"] == "active":
                    self.recover(current, "Experiment duration elapsed" if DEMO else "Demo mode disabled")
            return
        if now - row["last_sample"] < 5:
            return
        measure = await self.measure(row["target"])
        async with self.lock:
            data = self.get(row["id"])
            if data["status"] != row["status"]:
                return
            data["last_sample"] = now
            if data["status"] == "active":
                data["peak"] = self.observe_peak(data, measure)
            else:
                data["after"] = measure
                elapsed = now - data["ended_at"]
                result = self.recovered(data, measure)
                grace = 1 if data["kind"] in ("service_failure", "pod_restart") else 25
                maximum = data["duration"] if data["kind"] == "pod_restart" else RECOVERY_TIMEOUT
                if (elapsed >= grace and result) or elapsed >= maximum:
                    outcome = "recovered" if result else "unmeasured" if result is None else "recovery_timeout"
                    data.update(status="complete", outcome=outcome,
                                recovery_seconds=round(elapsed, 1) if result else None)
                    self.event(data, {"recovered": "Recovery measured", "unmeasured": "Recovery signal unavailable",
                                      "recovery_timeout": "Recovery window elapsed"}[outcome])
                    self.finished.add(1, {"kind": data["kind"], "outcome": outcome})
            self.save(data)

    async def run(self):
        while True:
            await asyncio.gather(*(self.tick(row) for row in self.active_targets))
            await asyncio.sleep(1)


@router.get("/api/experiments")
async def get_experiments(request: Request):
    return request.app.state.experiments.state()


@router.post("/api/experiments", status_code=201)
async def start_experiment(payload: StartExperiment, request: Request):
    return await request.app.state.experiments.start(payload)


@router.post("/api/experiments/{id}/stop")
async def stop_experiment(id: UUID, request: Request):
    return await request.app.state.experiments.stop(str(id))


@router.get("/internal/faults/{target}")
async def service_faults(target: Target, request: Request, x_blackbox_key: str = Header(default="")):
    if not internal_authorized(x_blackbox_key):
        raise HTTPException(403, "Internal control request required")
    return request.app.state.experiments.faults(target)
