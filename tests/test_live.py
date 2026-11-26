import os
import time

import httpx
import pytest

CONTROL = os.getenv("BLACKBOX_TEST_CONTROL_URL", "http://127.0.0.1:8100")
GATEWAY = os.getenv("BLACKBOX_TEST_GATEWAY_URL", "http://127.0.0.1:8101")
GRAFANA = os.getenv("BLACKBOX_TEST_GRAFANA_URL", "http://127.0.0.1:3001")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("BLACKBOX_INTEGRATION") != "1", reason="Start the local demo stack first"),
]


@pytest.fixture
def client():
    with httpx.Client(base_url=CONTROL, timeout=10, trust_env=False) as http:
        yield http


def eventually(read, predicate, timeout=40):
    expires = time.monotonic() + timeout
    while time.monotonic() < expires:
        value = read()
        if predicate(value):
            return value
        time.sleep(1)
    pytest.fail(f"Condition did not become true within {timeout}s. Last value: {value!r}"[:1000])


def api(client, path, **kwargs):
    response = client.get(path, **kwargs)
    response.raise_for_status()
    return response.json()


def post(client, path, payload):
    response = client.post(path, json=payload)
    response.raise_for_status()
    return response.json()


def order(client, scenario="valid"):
    return post(client, "/api/requests", {"scenario": scenario})


def test_full_order_trace_and_correlated_logs(client):
    assert all(service["ready"] for service in api(client, "/api/infrastructure")["services"])
    assert client.get("/internal/faults/orders").status_code == 403
    assert order(client, "invalid_token")["status"] == 401
    assert order(client, "invalid_order")["status"] == 422
    result = order(client)
    assert result["status"] == 202
    trace_id, order_id = result["trace_id"], result["order_id"]

    def spans():
        response = client.get(f"/api/traces/{trace_id}")
        return response.json().get("spans", []) if response.is_success else []

    records = eventually(spans, lambda rows: any(row["name"] == "worker.fulfill" for row in rows))
    assert {row["service"] for row in records} == {"gateway", "orders", "worker"}
    by_name = {row["name"]: row for row in records}
    assert by_name["kafka.consume"]["parent_id"] == by_name["kafka.publish"]["id"]
    assert by_name["worker.process"]["parent_id"] == by_name["kafka.consume"]["id"]
    assert by_name["kafka.publish"]["attributes"]["messaging.message.id"] == order_id

    def logs():
        return api(client, "/api/logs", params={"trace_id": trace_id})["entries"]

    rows = eventually(logs, lambda entries: any(row["message"] == "Order fulfilled" for row in entries))
    assert all(row["trace_id"] == trace_id for row in rows)
    assert {row["order_id"] for row in rows} == {order_id}
    assert any(row["message"] == "Order accepted" for row in rows)
    assert eventually(lambda: api(client, "/api/hero-trace"), lambda item: bool(item["trace_id"]))["spans"]


def test_prometheus_and_grafana(client):
    eventually(lambda: api(client, "/api/overview"), lambda data: data["summary"]["rate"] is not None)
    assert api(client, "/api/metrics", params={"key": "memory"})["series"]
    readiness = {target["name"]: target["ready"] for target in api(client, "/api/pipeline")["targets"]}
    assert {"blackbox-metrics", "otel-collector", "prometheus", "loki", "tempo", "grafana"} <= set(readiness)
    assert all(readiness.values())
    response = client.get(f"{GRAFANA}/api/search", params={"tag": "blackbox"})
    response.raise_for_status()
    assert {record["uid"] for record in response.json()} == {
        "blackbox-services", "blackbox-infrastructure", "blackbox-kafka", "blackbox-chaos",
    }
    for uid in ("prometheus", "loki", "tempo"):
        data = api(client, f"{GRAFANA}/api/datasources/uid/{uid}")
        assert data["type"] == uid


@pytest.fixture
def steady_traffic(client):
    previous = api(client, "/api/traffic")["profile"]
    post(client, "/api/traffic", {"profile": "steady"})
    try:
        yield
    finally:
        post(client, "/api/traffic", {"profile": previous})


def experiment(client, id):
    return next(row for row in api(client, "/api/experiments")["entries"] if row["id"] == id)


def start(client, kind, target, severity=100, duration=18):
    return post(client, "/api/experiments", {"kind": kind, "target": target, "severity": severity, "duration": duration})


def test_traffic_profiles_and_kind_gating(client, steady_traffic):
    assert api(client, "/api/experiments")["enabled"]
    for profile in ("bursty", "concurrent", "off", "steady"):
        assert post(client, "/api/traffic", {"profile": profile})["profile"] == profile
    if api(client, "/api/infrastructure")["mode"] != "kubernetes":
        result = client.post("/api/experiments", json={"kind": "pod_restart", "target": "orders", "pod": "orders-test"})
        assert result.status_code == 403


def test_latency_injection_and_persisted_recovery(client, steady_traffic):
    eventually(lambda: api(client, "/api/overview"), lambda data: (data["summary"]["p95"] or 0) > 0)
    record = start(client, "latency", "orders", severity=40, duration=23)
    id = record["id"]
    try:
        result = eventually(lambda: order(client), lambda result: result["status"] == 202 and result["duration_ms"] > 750)
        assert result["trace_id"]
        during = eventually(lambda: experiment(client, id), lambda item: ((item["peak"] or {}).get("p95_ms") or 0) >= 600)
        assert during["peak"]["p95_ms"] > during["baseline"]["p95_ms"]
    finally:
        post(client, f"/api/experiments/{id}/stop", {})
    recovered = eventually(lambda: experiment(client, id), lambda item: item["status"] == "complete", timeout=75)
    assert recovered["outcome"] == "recovered"
    assert recovered["recovery_seconds"] is not None
    assert recovered["after"]["p95_ms"] < recovered["peak"]["p95_ms"]
    assert recovered["events"][-1]["message"] == "Recovery measured"


def test_error_and_kafka_slowdown(client, steady_traffic):
    error = start(client, "error", "orders", duration=24)
    try:
        failure = eventually(lambda: order(client), lambda row: row["status"] == 500)
        assert failure["trace_id"]
        eventually(lambda: experiment(client, error["id"]), lambda item: ((item["peak"] or {}).get("errors_pct") or 0) > 0)
    finally:
        post(client, f"/api/experiments/{error['id']}/stop", {})
    eventually(lambda: order(client), lambda row: row["status"] == 202)

    slow = start(client, "kafka_slowdown", "worker", severity=70, duration=40)
    try:
        during = eventually(lambda: experiment(client, slow["id"]),
                            lambda item: ((item["peak"] or {}).get("lag") or 0) > 3)
        assert during["peak"]["lag"] > (during["baseline"]["lag"] or 0)
    finally:
        post(client, f"/api/experiments/{slow['id']}/stop", {})


def test_bounded_cpu_and_service_unavailability(client, steady_traffic):
    cpu = start(client, "cpu", "gateway", severity=80, duration=18)
    try:
        eventually(lambda: order(client), lambda row: row["status"] == 202 and row["duration_ms"] >= 145)
        eventually(lambda: experiment(client, cpu["id"]), lambda item: ((item["peak"] or {}).get("cpu") or 0) > .08)
    finally:
        post(client, f"/api/experiments/{cpu['id']}/stop", {})
    eventually(lambda: experiment(client, cpu["id"]), lambda item: item["status"] == "complete", timeout=75)
    fault = start(client, "service_failure", "gateway", duration=10)
    try:
        eventually(lambda: client.get(f"{GATEWAY}/readyz").status_code, lambda code: code == 503)
        assert client.get(f"{GATEWAY}/healthz").status_code == 200
        assert order(client)["status"] == 503
    finally:
        post(client, f"/api/experiments/{fault['id']}/stop", {})
    eventually(lambda: client.get(f"{GATEWAY}/readyz").status_code, lambda code: code == 200)
    completed = eventually(lambda: experiment(client, fault["id"]), lambda item: item["status"] == "complete")
    assert completed["outcome"] == "recovered"


def test_kind_pod_restart(client):
    if os.getenv("BLACKBOX_K8S_RESTART_TEST") != "1":
        pytest.skip("Set BLACKBOX_K8S_RESTART_TEST=1 to test replacing an orders pod in the local kind cluster")
    state = api(client, "/api/experiments")
    assert state["pod_restart"]

    def ready_orders():
        infra = api(client, "/api/infrastructure")
        assert infra["mode"] == "kubernetes"
        return [pod for pod in infra["pods"] if pod["service"] == "orders" and pod["ready"]]

    before = eventually(ready_orders, bool)
    order_pod = before[0]
    record = post(client, "/api/experiments", {
        "kind": "pod_restart", "target": "orders", "pod": order_pod["name"], "duration": 90,
    })
    finished = eventually(lambda: experiment(client, record["id"]),
                          lambda item: item["status"] == "complete", timeout=100)
    assert finished["outcome"] == "recovered"
    assert order_pod["uid"] not in {pod["uid"] for pod in ready_orders()}
    assert order(client)["status"] == 202
