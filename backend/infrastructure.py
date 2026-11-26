import asyncio
import os
import ssl
from pathlib import Path

import httpx
from opentelemetry.metrics import Observation

from blackbox.config import GATEWAY_URL, KAFKA, ORDERS_URL, WORKER_URL

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")
NAMESPACE = "blackbox"
PROBES = {"gateway": GATEWAY_URL, "orders": ORDERS_URL, "worker": WORKER_URL}
KUBE = "https://kubernetes.default.svc"
WORKLOADS = ("gateway", "orders", "worker", "kafka", "control", "frontend", "otel-collector",
             "prometheus", "loki", "tempo", "grafana")


def quantity(value):
    if value is None:
        return None
    units = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3,
             "k": 1000, "M": 1000**2, "G": 1000**3}
    for suffix, multiplier in units.items():
        if value.endswith(suffix):
            return float(value[:-len(suffix)]) * multiplier
    return float(value)


class Infrastructure:
    def __init__(self, http, telemetry):
        self.http = http
        self.kube = None
        self.mode = "kubernetes" if os.getenv("KUBERNETES_SERVICE_HOST") and ACCOUNT.exists() else "compose"
        if self.mode == "kubernetes":
            self.kube = httpx.AsyncClient(base_url=KUBE, timeout=3,
                                         verify=ssl.create_default_context(cafile=str(ACCOUNT / "ca.crt")))
        self.snapshot = {"mode": self.mode, "services": [], "pods": [], "deployments": [], "resource_metrics": False}
        for name, field in (("ready", "ready"), ("restarts", "restarts"), ("cpu_cores", "cpu"), ("memory_bytes", "memory")):
            telemetry.meter.create_observable_gauge(f"blackbox_pod_{name}", [
                lambda _, field=field: [
                    Observation(float(pod[field]), {"pod": pod["name"], "workload": pod["service"]})
                    for pod in self.snapshot["pods"] if pod[field] is not None
                ],
            ])
        telemetry.meter.create_observable_gauge("blackbox_service_ready", [
            lambda _: [Observation(int(row["ready"]), {"service": row["name"]})
                       for row in self.snapshot["services"]],
        ])

    async def kube_request(self, method, path, **kwargs):
        if self.kube is None:
            raise RuntimeError("Kubernetes is unavailable")
        token = (ACCOUNT / "token").read_text().strip()
        response = await self.kube.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
        response.raise_for_status()
        return response.json()

    async def probe(self, service, url):
        try:
            response = await self.http.get(f"{url}/readyz", timeout=1.6)
            return {"name": service, "ready": response.is_success}
        except httpx.HTTPError:
            return {"name": service, "ready": False}

    async def probe_kafka(self):
        try:
            host, port = KAFKA.split(",")[0].rsplit(":", 1)
            async with asyncio.timeout(1.6):
                _, connection = await asyncio.open_connection(host, int(port))
                connection.close()
                await connection.wait_closed()
            return {"name": "kafka", "ready": True}
        except (TimeoutError, OSError, ValueError):
            return {"name": "kafka", "ready": False}

    async def items(self, path):
        try:
            return (await self.kube_request("GET", path)).get("items", [])
        except httpx.HTTPError:
            return None

    async def sample_kubernetes(self):
        pods, deployments, usage = await asyncio.gather(
            self.items(f"/api/v1/namespaces/{NAMESPACE}/pods"),
            self.items(f"/apis/apps/v1/namespaces/{NAMESPACE}/deployments"),
            self.items(f"/apis/metrics.k8s.io/v1beta1/namespaces/{NAMESPACE}/pods"),
        )
        use_by_pod = {item["metadata"]["name"]: item["containers"] for item in usage or []}
        return [self.pod_row(pod, use_by_pod) for pod in pods or []
                if pod["metadata"].get("labels", {}).get("app") in WORKLOADS], [
            {"name": item["metadata"]["name"], "desired": item["spec"].get("replicas", 1),
             "ready": item.get("status", {}).get("readyReplicas", 0)}
            for item in deployments or [] if item["metadata"]["name"] in WORKLOADS
        ], usage is not None

    @staticmethod
    def pod_row(pod, use_by_pod):
        meta, status = pod["metadata"], pod.get("status", {})
        name = meta["name"]
        utilization = use_by_pod.get(name)

        def total(source, key):
            data = [quantity(item.get(key)) for item in source]
            return sum(value for value in data if value is not None) if any(v is not None for v in data) else None

        limits = [item.get("resources", {}).get("limits", {}) for item in pod["spec"]["containers"]]
        return {
            "name": name, "service": meta["labels"]["app"], "phase": status.get("phase", "Pending"),
            "uid": meta["uid"],
            "ready": any(c["type"] == "Ready" and c["status"] == "True" for c in status.get("conditions", [])),
            "restarts": sum(item["restartCount"] for item in status.get("containerStatuses", [])),
            "cpu": total([item["usage"] for item in utilization], "cpu") if utilization else None,
            "memory": total([item["usage"] for item in utilization], "memory") if utilization else None,
            "cpu_limit": total(limits, "cpu"),
            "memory_limit": total(limits, "memory"),
        }

    async def run(self):
        while True:
            services = await asyncio.gather(*(self.probe(service, url) for service, url in PROBES.items()),
                                             self.probe_kafka())
            pods, deployments, usage = await self.sample_kubernetes() if self.kube else ([], [], False)
            self.snapshot = {"mode": self.mode, "services": services, "pods": pods,
                             "deployments": deployments, "resource_metrics": usage}
            await asyncio.sleep(3)

    async def close(self):
        if self.kube:
            await self.kube.aclose()
