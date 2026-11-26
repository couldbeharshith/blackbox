import asyncio
import logging
import random
from contextlib import asynccontextmanager

from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError
from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError

from blackbox.config import GROUP, KAFKA, TOPIC
from blackbox.models import OrderEvent

logger = logging.getLogger(__name__)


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
        return
    for attempt in range(1, 4):
        try:
            await fulfill(event)
            return
        except RetryableError:
            if attempt == 3:
                logger.exception("Order failed after three attempts", extra={"order_id": str(event.order_id)})
                return
            logger.warning("Retrying order fulfillment", extra={"order_id": str(event.order_id), "attempt": attempt})
            await asyncio.sleep(0.15 * attempt)


async def consume(app: FastAPI):
    while True:
        consumer = AIOKafkaConsumer(
            TOPIC, bootstrap_servers=KAFKA, group_id=GROUP,
            auto_offset_reset="earliest", enable_auto_commit=False,
            max_poll_interval_ms=60_000, request_timeout_ms=10_000,
        )
        try:
            await consumer.start()
            app.state.consumer = consumer
            while True:
                records = await consumer.getmany(timeout_ms=500, max_records=1)
                for partition, messages in records.items():
                    for message in messages:
                        await process_event(message.value)
                        await consumer.commit({partition: message.offset + 1})
        except (KafkaError, OSError) as exc:
            logger.warning("Kafka consumer disconnected: %s", exc)
        finally:
            app.state.consumer = None
            await consumer.stop()
        await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.consumer = None
    task = asyncio.create_task(consume(app))
    try:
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
    if request.app.state.consumer is None:
        raise HTTPException(503, "Kafka consumer is connecting")
    return {"service": "worker", "status": "ready"}
