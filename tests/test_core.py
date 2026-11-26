import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from pydantic import ValidationError

from backend import experiments
from backend.database import database
from backend.infrastructure import quantity
from blackbox.config import JWT_SECRET
from blackbox.faults import Fault, Faults
from blackbox.models import Order
from blackbox.telemetry import Telemetry, incoming_context, outgoing_headers
from services.gateway.main import authenticated_user


@pytest.mark.parametrize("payload", [
    {"product": "missing", "quantity": 1},
    {"product": "relay", "quantity": 0},
    {"product": "relay", "quantity": 26},
    {"product": "relay", "quantity": "2"},
    {"product": "relay", "quantity": 2, "extra": True},
])
def test_order_validation(payload):
    with pytest.raises(ValidationError):
        Order.model_validate(payload)


@pytest.mark.parametrize(("subject", "issuer", "minutes", "valid"), [
    ("operator", "blackbox", 5, True),
    ("guest", "blackbox", 5, False),
    ("operator", "another-service", 5, False),
    ("operator", "blackbox", -1, False),
])
def test_jwt_validation(subject, issuer, minutes, valid):
    token = jwt.encode({"iss": issuer, "sub": subject, "exp": datetime.now(timezone.utc) + timedelta(minutes=minutes)},
                       JWT_SECRET, algorithm="HS256")
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    if valid:
        assert authenticated_user(credentials) == subject
    else:
        with pytest.raises(HTTPException) as error:
            authenticated_user(credentials)
        assert error.value.status_code == 401


def test_kafka_trace_context():
    provider = TracerProvider()
    tracer = provider.get_tracer("test")
    with tracer.start_as_current_span("kafka.publish") as publish:
        headers = outgoing_headers()
        original = publish.get_span_context()
    assert dict(headers)["traceparent"].startswith(b"00-")
    assert trace.get_current_span(incoming_context(headers)).get_span_context().span_id == original.span_id
    with tracer.start_as_current_span("kafka.consume", context=incoming_context(headers)) as consume:
        assert consume.get_span_context().trace_id == original.trace_id
        assert consume.parent.span_id == original.span_id
    provider.shutdown()


async def test_expired_fault_is_ignored_and_error_fault_is_deterministic():
    faults = Faults("orders", Telemetry("test"))
    faults.faults["error"] = Fault("previous", "error", 100, time.time() - 1)
    await faults.apply(http=True)
    faults.faults["error"] = Fault("current", "error", 100, time.time() + 5)
    with pytest.raises(HTTPException) as error:
        await faults.apply(http=True)
    assert error.value.status_code == 500


@pytest.mark.parametrize(("value", "expected"), [("25m", .025), ("1000000n", .001), ("12Mi", 12 * 1024**2), (None, None)])
def test_kubernetes_quantity(value, expected):
    assert quantity(value) == expected


class Infra:
    kube = None
    snapshot = {"services": [], "pods": [], "deployments": []}
    kube_request = None


def local_experiments(tmp_path, infra=None):
    engine, sessions = database(f"sqlite:///{tmp_path}/control.sqlite")
    return engine, experiments.Experiments(None, sessions, infra or Infra(), Telemetry("test"))


async def test_demo_disabled_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(experiments, "DEMO", False)
    engine, manager = local_experiments(tmp_path)
    try:
        with pytest.raises(HTTPException) as error:
            await manager.start(experiments.StartExperiment(kind="latency", target="orders"))
        assert error.value.status_code == 403
        assert manager.faults("orders") == []
    finally:
        engine.dispose()


async def test_sqlite_persists_stop_and_prevents_overlap(tmp_path, monkeypatch):
    monkeypatch.setattr(experiments, "DEMO", True)
    engine, manager = local_experiments(tmp_path)
    manager.measure = AsyncMock(return_value={"p95_ms": 20})
    try:
        scenario = experiments.StartExperiment(kind="latency", target="orders")
        record = await manager.start(scenario)
        assert manager.faults("orders")[0]["kind"] == "latency"
        assert not manager.faults("worker")
        with pytest.raises(HTTPException) as error:
            await manager.start(scenario)
        assert error.value.status_code == 409
        assert (await manager.stop(record["id"]))["status"] == "recovering"
        assert manager.faults("orders") == []
    finally:
        engine.dispose()
    engine, reopened = local_experiments(tmp_path)
    try:
        assert reopened.get(record["id"])["events"][-1]["message"] == "Stopped by the operator"
    finally:
        engine.dispose()


async def test_pod_restart_checks_target_and_uid(tmp_path, monkeypatch):
    monkeypatch.setattr(experiments, "DEMO", True)
    monkeypatch.setattr(experiments, "POD_RESTART", True)
    infra = Infra()
    infra.kube = object()
    infra.snapshot = {
        "services": [], "deployments": [{"name": "orders", "desired": 1}],
        "pods": [{"name": "orders-demo", "uid": "uid-1", "service": "orders", "ready": True}],
    }
    infra.kube_request = AsyncMock()
    engine, manager = local_experiments(tmp_path, infra)
    manager.measure = AsyncMock(return_value={})
    try:
        with pytest.raises(HTTPException) as error:
            await manager.start(experiments.StartExperiment(kind="pod_restart", target="gateway", pod="orders-demo"))
        assert error.value.status_code == 422
        infra.kube_request.assert_not_awaited()

        record = await manager.start(experiments.StartExperiment(kind="pod_restart", target="orders", pod="orders-demo"))
        method, path = infra.kube_request.call_args.args
        assert method == "DELETE"
        assert path == "/api/v1/namespaces/blackbox/pods/orders-demo"
        assert infra.kube_request.call_args.kwargs["json"]["preconditions"] == {"uid": "uid-1"}
        assert record["status"] == "recovering"
        assert not manager.recovered(record, {})
        infra.snapshot["pods"] = [{"name": "orders-new", "uid": "uid-2", "service": "orders", "ready": True}]
        assert manager.recovered(record, {})
    finally:
        engine.dispose()


async def test_tempo_search_restores_leading_zeroes(monkeypatch):
    from backend import telemetry_api

    async def fetch(*args, **kwargs):
        return {"traces": [{"traceID": "123abc", "startTimeUnixNano": "1800000000000000000"}]}

    monkeypatch.setattr(telemetry_api, "fetch", fetch)
    results = await telemetry_api.trace_list(None)
    assert results["entries"][0]["trace_id"] == "123abc".zfill(32)


async def test_manual_receipts_are_bounded_and_persisted(tmp_path, monkeypatch):
    import httpx

    from backend import traffic

    monkeypatch.setattr(traffic, "RECEIPT_LIMIT", 2)
    engine, sessions = database(f"sqlite:///{tmp_path}/receipts.sqlite")
    transport = httpx.MockTransport(lambda _: httpx.Response(401))
    try:
        async with httpx.AsyncClient(transport=transport) as client:
            simulator = traffic.Traffic(client, sessions)
            receipts = [await simulator.send("invalid_token", "manual") for _ in range(3)]
            reopened = traffic.Traffic(client, sessions)
            assert reopened.state()["events"] == receipts[:0:-1]
    finally:
        engine.dispose()
