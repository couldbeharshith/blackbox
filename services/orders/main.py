import asyncio
import logging
import random
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError
from opentelemetry.trace import SpanKind
from fastapi import FastAPI, Header, HTTPException, Request

from blackbox.config import INTERNAL_KEY, KAFKA, TOPIC
from blackbox.faults import Faults
from blackbox.models import Order, OrderEvent
from blackbox.telemetry import Telemetry, outgoing_headers, set_span_error

logger = logging.getLogger(__name__)
telemetry = Telemetry("orders")
faults = Faults("orders", telemetry)
published = telemetry.meter.create_counter("blackbox_kafka_messages_published")


async def connect_producer(app: FastAPI):
    while True:
        producer = AIOKafkaProducer(bootstrap_servers=KAFKA, acks="all", request_timeout_ms=3000)
        try:
            await producer.start()
        except (KafkaError, OSError) as exc:
            await producer.stop()
            logger.warning("Kafka producer connection failed: %s", exc)
            await asyncio.sleep(2)
            continue
        except asyncio.CancelledError:
            await producer.stop()
            raise
        app.state.producer = producer
        return


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.producer = None
    connection = asyncio.create_task(connect_producer(app))
    try:
        async with faults.lifespan():
            yield
    finally:
        connection.cancel()
        await asyncio.gather(connection, return_exceptions=True)
        if app.state.producer is not None:
            await app.state.producer.stop()


app = FastAPI(title="BLACKBOX Orders", lifespan=lifespan)


@app.get("/healthz")
async def health():
    return {"service": "orders", "status": "alive"}


@app.get("/readyz")
async def ready(request: Request):
    if faults.unready:
        raise HTTPException(503, "Service failure experiment is active")
    if request.app.state.producer is None:
        raise HTTPException(503, "Kafka producer is connecting")
    return {"service": "orders", "status": "ready"}


@app.post("/orders", status_code=202)
async def accept_order(
    order: Order, request: Request, x_blackbox_key: str = Header(default=""),
    x_blackbox_user: str = Header(default="", max_length=64),
):
    if not secrets.compare_digest(x_blackbox_key.encode(), INTERNAL_KEY.encode()) or not x_blackbox_user:
        raise HTTPException(403, "Internal gateway request required")
    await faults.apply(http=True)
    producer = request.app.state.producer
    if producer is None:
        raise HTTPException(503, "Kafka producer is connecting")
    event = OrderEvent(**order.model_dump(), order_id=uuid4(), user=x_blackbox_user,
                       created_at=datetime.now(timezone.utc))
    with telemetry.tracer.start_as_current_span("orders.prepare"):
        await asyncio.sleep(random.uniform(0.025, 0.085))
    await publish_order(producer, event)
    logger.info("Order accepted", extra={"order_id": str(event.order_id)})
    return {"order_id": event.order_id, "status": "queued"}


async def publish_order(producer: AIOKafkaProducer, event: OrderEvent):
    with telemetry.tracer.start_as_current_span(
        "kafka.publish", kind=SpanKind.PRODUCER,
        attributes={"messaging.system": "kafka", "messaging.destination.name": TOPIC,
                    "messaging.operation.name": "publish", "messaging.message.id": str(event.order_id)},
    ) as span:
        try:
            async with asyncio.timeout(4):
                metadata = await producer.send_and_wait(
                    TOPIC, key=event.order_id.bytes, value=event.model_dump_json().encode(),
                    headers=outgoing_headers(),
                )
            span.set_attribute("messaging.kafka.offset", metadata.offset)
        except (KafkaError, TimeoutError) as exc:
            span.record_exception(exc)
            set_span_error(span, "Kafka publish failed")
            published.add(1, {**telemetry.labels, "outcome": "failed"})
            logger.exception("Order publish failed")
            raise HTTPException(503, "Kafka could not accept the order") from exc
        published.add(1, {**telemetry.labels, "outcome": "accepted"})


telemetry.instrument(app)
