import asyncio
import logging
import random
import time
from contextlib import asynccontextmanager

from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError
from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError
from opentelemetry.trace import SpanKind

from blackbox.config import GROUP, KAFKA, TOPIC
from blackbox.faults import Faults
from blackbox.models import OrderEvent
from blackbox.telemetry import BUCKETS, Telemetry, incoming_context, set_span_error

logger = logging.getLogger(__name__)
telemetry = Telemetry("worker")
faults = Faults("worker", telemetry)
processed = telemetry.meter.create_counter("blackbox_kafka_messages_processed")
failed = telemetry.meter.create_counter("blackbox_worker_failures")
retried = telemetry.meter.create_counter("blackbox_worker_retries")
duration = telemetry.meter.create_histogram("blackbox_worker_duration_seconds", explicit_bucket_boundaries_advisory=BUCKETS)
lag = telemetry.meter.create_gauge("blackbox_kafka_consumer_lag")


class RetryableError(Exception):
    pass


async def fulfill(event: OrderEvent):
    await asyncio.sleep(random.uniform(0.04, 0.12))
    if random.random() < 0.025:
        raise RetryableError("Simulated transient fulfillment failure")
    logger.info("Order fulfilled", extra={"order_id": str(event.order_id)})


async def process_event(raw: bytes):
    try:
        event = OrderEvent.model_validate_json(raw)
    except ValidationError:
        logger.exception("Discarded malformed order event")
        return "invalid"
    for attempt in range(1, 4):
        try:
            with telemetry.tracer.start_as_current_span("worker.fulfill", attributes={"blackbox.attempt": attempt}):
                await fulfill(event)
            return "fulfilled"
        except RetryableError:
            failed.add(1, telemetry.labels)
            if attempt == 3:
                logger.exception("Order failed after three attempts", extra={"order_id": str(event.order_id)})
                return "failed"
            retried.add(1, telemetry.labels)
            logger.warning("Retrying order fulfillment", extra={"order_id": str(event.order_id), "attempt": attempt})
            await asyncio.sleep(0.15 * attempt)


async def record_lag(consumer: AIOKafkaConsumer):
    while True:
        try:
            partitions = consumer.assignment()
            total = 0
            if partitions:
                async with asyncio.timeout(4):
                    end = await consumer.end_offsets(partitions)
                    start = await consumer.beginning_offsets(partitions)
                    for partition in partitions:
                        committed = await consumer.committed(partition)
                        total += max(end[partition] - max(committed or 0, start[partition]), 0)
            lag.set(total, telemetry.labels)
        except (KafkaError, TimeoutError):
            logger.warning("Could not sample Kafka consumer lag")
        await asyncio.sleep(5)


async def handle_message(consumer, partition, message):
    with telemetry.tracer.start_as_current_span(
        "kafka.consume", kind=SpanKind.CONSUMER, context=incoming_context(message.headers),
        attributes={"messaging.system": "kafka", "messaging.destination.name": TOPIC,
                    "messaging.consumer.group.name": GROUP, "messaging.kafka.offset": message.offset},
    ):
        with telemetry.tracer.start_as_current_span("worker.process") as span:
            started = time.perf_counter()
            while faults.unready:
                fault = faults.get("service_failure")
                if fault:
                    faults.mark(fault)
                await asyncio.sleep(1)
            await faults.apply()
            outcome = await process_event(message.value)
            labels = {**telemetry.labels, "outcome": outcome}
            processed.add(1, labels)
            duration.record(time.perf_counter() - started, labels)
            if outcome != "fulfilled":
                set_span_error(span, outcome)
        await consumer.commit({partition: message.offset + 1})


async def consume(app: FastAPI):
    while True:
        consumer = AIOKafkaConsumer(
            TOPIC, bootstrap_servers=KAFKA, group_id=GROUP,
            auto_offset_reset="earliest", enable_auto_commit=False,
            max_poll_interval_ms=240_000, request_timeout_ms=10_000,
        )
        sampler = None
        try:
            await consumer.start()
            app.state.consumer = consumer
            sampler = asyncio.create_task(record_lag(consumer))
            while True:
                if faults.unready:
                    await asyncio.sleep(0.5)
                    continue
                records = await consumer.getmany(timeout_ms=500, max_records=1)
                for partition, messages in records.items():
                    for message in messages:
                        await handle_message(consumer, partition, message)
        except (KafkaError, OSError) as exc:
            logger.warning("Kafka consumer disconnected: %s", exc)
        finally:
            app.state.consumer = None
            if sampler is not None:
                sampler.cancel()
                await asyncio.gather(sampler, return_exceptions=True)
            await consumer.stop()
        await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.consumer = None
    task = asyncio.create_task(consume(app))
    try:
        async with faults.lifespan():
            yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title="BLACKBOX Worker", lifespan=lifespan)


@app.get("/healthz")
async def health():
    return {"service": "worker", "status": "alive"}


@app.get("/readyz")
async def ready(request: Request):
    if faults.unready:
        raise HTTPException(503, "Service failure experiment is active")
    if request.app.state.consumer is None:
        raise HTTPException(503, "Kafka consumer is connecting")
    return {"service": "worker", "status": "ready"}


telemetry.instrument(app)
