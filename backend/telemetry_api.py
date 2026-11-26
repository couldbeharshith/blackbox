import asyncio
import base64
import math
import os
import time

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

SIGNALS = {
    "prometheus": os.getenv("BLACKBOX_PROMETHEUS_URL", "http://localhost:9090"),
    "loki": os.getenv("BLACKBOX_LOKI_URL", "http://localhost:3100"),
    "tempo": os.getenv("BLACKBOX_TEMPO_URL", "http://localhost:3200"),
}
WINDOWS = {"5m": 300, "15m": 900, "1h": 3600}
RATE = 'sum by(service) (rate(blackbox_http_requests_total{service=~"gateway|orders"}[1m]))'
ERRORS = 'sum by(service) (rate(blackbox_http_requests_total{service=~"gateway|orders",status=~"5.."}[1m]))'
ERROR_RATE = f"100 * ({ERRORS} or 0 * ({RATE})) / clamp_min(({RATE}), 0.001)"
CPU = "sum by(service) (blackbox_process_cpu_cores)"
MEMORY = "sum by(service) (blackbox_process_memory_bytes) / 1048576"
LAG = "sum(blackbox_kafka_consumer_lag)"
WORKER_RATE = "sum(rate(blackbox_kafka_messages_processed_total[1m]))"
PUBLISHED_RATE = 'sum(rate(blackbox_kafka_messages_published_total{outcome="accepted"}[1m]))'
HTTP_DISTRIBUTION = 'sum by(le,service) (rate(blackbox_http_duration_seconds_bucket{route="/orders"}[1m]))'
WORKER_DISTRIBUTION = "sum by(le,service) (rate(blackbox_worker_duration_seconds_bucket[1m]))"
DISTRIBUTION = f"({HTTP_DISTRIBUTION}) or ({WORKER_DISTRIBUTION})"
P95 = f"1000 * histogram_quantile(0.95, {DISTRIBUTION})"
METRICS = {
    "traffic": {"label": "Request rate", "unit": "req/s", "query": RATE},
    "latency": {"label": "p95 latency", "unit": "ms", "query": P95},
    "errors": {"label": "HTTP 5xx rate", "unit": "%", "query": ERROR_RATE},
    "cpu": {"label": "CPU usage", "unit": "cores", "query": CPU},
    "memory": {"label": "Memory usage", "unit": "MiB", "query": MEMORY},
    "lag": {"label": "Kafka consumer lag", "unit": "messages", "query": LAG},
    "worker": {"label": "Worker throughput", "unit": "events/s", "query": WORKER_RATE},
}
router = APIRouter(prefix="/api")


def number(value):
    try:
        numeric = float(value)
    except (ValueError, TypeError):
        return None
    return round(numeric, 3) if math.isfinite(numeric) else None


async def fetch(client, signal, path, **kwargs):
    try:
        response = await client.get(f"{SIGNALS[signal]}{path}", **kwargs)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, f"{signal.title()} is unavailable") from exc


async def instant(client, query, at=None):
    params = {"query": query}
    if at is not None:
        params["time"] = at
    data = await fetch(client, "prometheus", "/api/v1/query", params=params)
    return {result["metric"].get("service", "value"): number(result["value"][1])
            for result in data["data"]["result"]}


async def metric_series(client, query, window):
    end = int(time.time())
    step = {"5m": 5, "15m": 10, "1h": 30}[window]
    end -= end % step
    data = await fetch(client, "prometheus", "/api/v1/query_range",
                       params={"query": query, "start": end - WINDOWS[window], "end": end, "step": step})
    rows = {}
    for result in data["data"]["result"]:
        name = result["metric"].get("service", "value")
        for timestamp, value in result.get("values", []):
            rows.setdefault(timestamp, {"time": timestamp})[name] = number(value)
    return [rows[timestamp] for timestamp in sorted(rows)]


@router.get("/metrics")
async def metrics(request: Request, key: str = "traffic", window: str = "15m"):
    if key not in METRICS or window not in WINDOWS:
        raise HTTPException(422, "Choose a supported metric and time window")
    metric = METRICS[key]
    series = await metric_series(request.app.state.http, metric["query"], window)
    return {**metric, "series": series, "options": {k: item["label"] for k, item in METRICS.items()}}


async def log_entries(client, service, level, trace_id, limit):
    selector = f'{{service_name="{service}"}}' if service else '{service_name=~"gateway|orders|worker|control"}'
    if level:
        pattern = "WARN|WARNING" if level == "WARNING" else level
        selector += f' | severity_text =~ "(?i){pattern}"'
    if trace_id:
        selector += f' | trace_id = "{trace_id}"'
    data = await fetch(
        client, "loki", "/loki/api/v1/query_range",
        params={"query": selector, "since": "1h", "limit": limit, "direction": "backward"},
        headers={"X-Loki-Response-Encoding-Flags": "categorize-labels"},
    )
    entries = []
    for stream in data["data"]["result"]:
        for row in stream["values"]:
            timestamp, message, *extra = row
            details = extra[0] if extra else {}
            metadata = {**stream["stream"], **details.get("structuredMetadata", details)}
            severity = metadata.get("severity_text", metadata.get("detected_level", "INFO")).upper()
            entries.append({
                "time": int(timestamp) / 1_000_000_000, "message": message,
                "service": metadata.get("service_name", "unknown"),
                "level": "WARNING" if severity == "WARN" else severity,
                "trace_id": metadata.get("trace_id"), "span_id": metadata.get("span_id"),
                "order_id": metadata.get("order_id"), "route": metadata.get("route"),
                "error": metadata.get("exception_message"),
            })
    return {"query": selector, "entries": sorted(entries, key=lambda row: row["time"], reverse=True)[:limit]}


@router.get("/logs")
async def logs(
    request: Request,
    service: str = Query("", pattern=r"^(|gateway|orders|worker|control)$"),
    level: str = Query("", pattern=r"^(|ERROR|WARNING|INFO)$"),
    trace_id: str = Query("", pattern=r"^(|[a-f0-9]{32})$"),
    limit: int = Query(50, ge=1, le=100),
):
    return await log_entries(request.app.state.http, service, level, trace_id, limit)


async def trace_list(client, service="", limit=20, completed=False):
    filters = []
    if service:
        filters.append(f'resource.service.name = "{service}"')
    if completed:
        filters.append('span:name = "worker.process"')
    query = "{ " + " && ".join(filters) + " }"
    end = int(time.time())
    data = await fetch(client, "tempo", "/api/search",
                       params={"q": query, "limit": limit, "start": end - 3600, "end": end})
    return {"query": query, "entries": [{
        "trace_id": item["traceID"].zfill(32), "service": item.get("rootServiceName"),
        "operation": item.get("rootTraceName"), "duration_ms": item.get("durationMs"),
        "time": int(item.get("startTimeUnixNano", "0")) / 1e9,
    } for item in data.get("traces", []) if item.get("traceID")]}


@router.get("/traces")
async def traces(request: Request, service: str = Query("", pattern=r"^(|gateway|orders|worker|control)$")):
    return await trace_list(request.app.state.http, service)


def attributes(entries):
    return {item["key"]: next(iter(item.get("value", {}).values()), "") for item in entries}


def span_id(value):
    if not value or len(value) == 16:
        return value or None
    return base64.b64decode(value).hex()


async def trace_detail(client, trace_id):
    response = await client.get(f"{SIGNALS['tempo']}/api/traces/{trace_id}", headers={"Accept": "application/json"})
    if response.status_code == 404:
        raise HTTPException(404, "Trace has not arrived or has expired")
    response.raise_for_status()
    batches = response.json().get("batches", [])
    spans = []
    for batch in batches:
        service = attributes(batch.get("resource", {}).get("attributes", [])).get("service.name", "unknown")
        for scope in batch.get("scopeSpans", []):
            for span in scope.get("spans", []):
                start, end = int(span["startTimeUnixNano"]), int(span["endTimeUnixNano"])
                spans.append({
                    "name": span["name"], "id": span_id(span["spanId"]), "parent_id": span_id(span.get("parentSpanId")),
                    "service": service, "start": start, "duration_ms": round((end - start) / 1e6, 3),
                    "status": span.get("status", {}).get("code", "STATUS_CODE_UNSET"),
                    "attributes": attributes(span.get("attributes", [])),
                })
    if not spans:
        raise HTTPException(404, "Trace has no spans yet")
    origin = min(span["start"] for span in spans)
    for span in spans:
        span["offset_ms"] = round((span.pop("start") - origin) / 1e6, 3)
    return {"trace_id": trace_id, "spans": sorted(spans, key=lambda span: span["offset_ms"])}


@router.get("/traces/{trace_id}")
async def trace(request: Request, trace_id: str):
    if len(trace_id) != 32 or any(char not in "0123456789abcdef" for char in trace_id):
        raise HTTPException(422, "Choose a valid trace ID")
    try:
        return await trace_detail(request.app.state.http, trace_id)
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Tempo is unavailable") from exc


@router.get("/hero-trace")
async def hero_trace(request: Request):
    try:
        client = request.app.state.http
        result = await trace_list(client, limit=5, completed=True)
        for entry in result["entries"]:
            try:
                detail = await trace_detail(client, entry["trace_id"])
            except HTTPException as exc:
                if exc.status_code == 404:
                    continue
                raise
            if {"gateway", "orders", "worker"} <= {span["service"] for span in detail["spans"]}:
                return detail
    except (HTTPException, httpx.HTTPError):
        pass
    return {"trace_id": None, "spans": []}


async def available(task, default):
    try:
        return await task
    except HTTPException:
        return default


@router.get("/overview")
async def overview(request: Request, window: str = "15m"):
    if window not in WINDOWS:
        raise HTTPException(422, "Choose a supported time window")
    client = request.app.state.http
    queries = {
        "requests": 'round(sum(increase(blackbox_http_requests_total{service="gateway"}[' + window + '])))',
        "rate": RATE, "errors": ERROR_RATE, "p95": P95,
        "p50": f"1000 * histogram_quantile(0.5, {DISTRIBUTION})",
        "p99": f"1000 * histogram_quantile(0.99, {DISTRIBUTION})",
        "cpu": CPU, "memory": MEMORY, "lag": LAG, "worker_rate": WORKER_RATE, "published_rate": PUBLISHED_RATE,
    }
    instant_tasks = [available(instant(client, value), None) for value in queries.values()]
    chart_keys = ("traffic", "latency", "errors", "cpu", "memory", "lag")
    chart_tasks = [available(metric_series(client, METRICS[key]["query"], window), []) for key in chart_keys]
    instant_results, chart_results, failures = await asyncio.gather(
        asyncio.gather(*instant_tasks), asyncio.gather(*chart_tasks),
        available(log_entries(client, "", "ERROR", "", 6), {"entries": []}),
    )
    summaries = dict(zip(queries, instant_results))
    return {
        "window": window, "generated_at": time.time(), "metrics_available": summaries["rate"] is not None,
        "summary": {key: (values or {}).get("gateway", (values or {}).get("value"))
                    for key, values in summaries.items()},
        "series": dict(zip(chart_keys, chart_results)),
        "active_experiments": sum(row["status"] == "active" for row in request.app.state.experiments.active_targets),
        "service_metrics": {key: values or {} for key, values in summaries.items()},
        "infrastructure": request.app.state.infra.snapshot,
        "failures": failures["entries"],
    }


@router.get("/pipeline")
async def pipeline(request: Request):
    data = await fetch(request.app.state.http, "prometheus", "/api/v1/query", params={"query": "up"})
    return {"targets": [{"name": item["metric"]["job"], "ready": number(item["value"][1]) == 1}
                        for item in data["data"]["result"]]}
