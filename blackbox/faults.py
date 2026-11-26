import asyncio
import logging
import random
import secrets
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from fastapi import HTTPException
from opentelemetry.trace import get_current_span

from blackbox.config import CONTROL_URL, DEMO, INTERNAL_KEY

logger = logging.getLogger(__name__)
CPU_SLOT = threading.Lock()


@dataclass(frozen=True)
class Fault:
    id: str
    kind: str
    severity: int
    expires: float


def internal_authorized(key: str):
    return secrets.compare_digest(key.encode(), INTERNAL_KEY.encode())


def burn_cpu(seconds: float):
    if not CPU_SLOT.acquire(blocking=False):
        return False
    try:
        deadline = time.thread_time() + seconds
        value = 1
        while time.thread_time() < deadline:
            for _ in range(500):
                value = (value * 1664525 + 1013904223) & 0xFFFFFFFF
        return True
    finally:
        CPU_SLOT.release()


class Faults:
    def __init__(self, service, telemetry):
        self.service = service
        self.telemetry = telemetry
        self.effects = telemetry.meter.create_counter("blackbox_fault_applications")
        self.faults: dict[str, Fault] = {}

    def get(self, kind):
        fault = self.faults.get(kind)
        return fault if fault and fault.expires > time.time() else None

    @property
    def unready(self):
        return self.get("service_failure") is not None

    @asynccontextmanager
    async def lifespan(self):
        task = asyncio.create_task(self.poll()) if DEMO else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.faults = {}

    async def poll(self):
        async with httpx.AsyncClient(timeout=1.5, trust_env=False, headers={"x-blackbox-key": INTERNAL_KEY}) as client:
            while True:
                try:
                    response = await client.get(f"{CONTROL_URL}/internal/faults/{self.service}")
                    response.raise_for_status()
                    updated = {item["kind"]: Fault(**item) for item in response.json()}
                    for kind, fault in updated.items():
                        if kind not in self.faults or self.faults[kind].id != fault.id:
                            logger.info("Fault enabled", extra={"fault": kind, "experiment_id": fault.id})
                    for kind, fault in self.faults.items():
                        if kind not in updated:
                            logger.info("Fault cleared", extra={"fault": kind, "experiment_id": fault.id})
                    self.faults = updated
                except (httpx.HTTPError, KeyError, TypeError, ValueError):
                    pass
                await asyncio.sleep(0.75)

    def mark(self, fault):
        labels = {**self.telemetry.labels, "fault": fault.kind}
        self.effects.add(1, labels)
        span = get_current_span()
        span.add_event("fault.applied", {"blackbox.fault": fault.kind, "blackbox.experiment_id": fault.id})
        span.set_attribute("blackbox.fault", fault.kind)

    async def apply(self, http=False):
        failure = self.get("service_failure")
        if http and failure:
            self.mark(failure)
            raise HTTPException(503, "Service failure experiment is active")
        error = self.get("error")
        if http and error and random.random() * 100 < error.severity:
            self.mark(error)
            raise HTTPException(500, "Error injection experiment is active")
        latency = self.get("latency")
        if latency:
            self.mark(latency)
            await asyncio.sleep(latency.severity * 0.02)
        cpu = self.get("cpu")
        if cpu and await asyncio.to_thread(burn_cpu, cpu.severity * 0.002):
            self.mark(cpu)
        slowdown = self.get("kafka_slowdown")
        if not http and slowdown:
            self.mark(slowdown)
            await asyncio.sleep(slowdown.severity * 0.025)
