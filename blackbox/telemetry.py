import json
import logging
import os
import time
from datetime import datetime, timezone
from uuid import uuid4

import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.metrics import Observation
from opentelemetry.propagators.textmap import Getter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

PROPAGATOR = TraceContextTextMapPropagator()
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.15, 0.25, 0.4, 0.6, 0.8, 1, 1.5, 2, 3, 5, 8)
logger = logging.getLogger("blackbox.http")


class KafkaHeaderGetter(Getter):
    def get(self, carrier, key):
        return [value.decode("ascii", errors="replace") for name, value in carrier if name == key and value]

    def keys(self, carrier):
        return [name for name, _ in carrier]


def outgoing_headers():
    carrier = {}
    PROPAGATOR.inject(carrier)
    return [(name, value.encode("ascii")) for name, value in carrier.items()]


def incoming_context(headers):
    return PROPAGATOR.extract(headers or (), getter=KafkaHeaderGetter())


def set_span_error(span, description):
    span.set_status(Status(StatusCode.ERROR, description))


class JsonFormatter(logging.Formatter):
    def __init__(self, service):
        super().__init__()
        self.service = service

    def format(self, record):
        context = trace.get_current_span().get_span_context()
        output = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "service": self.service,
            "level": record.levelname,
            "message": record.getMessage(),
            "trace_id": format(context.trace_id, "032x") if context.is_valid else None,
            "span_id": format(context.span_id, "016x") if context.is_valid else None,
        }
        for name in ("order_id", "attempt", "http_status", "route", "experiment_id", "fault"):
            if hasattr(record, name):
                output[name] = getattr(record, name)
        if record.exc_info:
            output["error"] = self.formatException(record.exc_info)
        return json.dumps(output)


class Telemetry:
    def __init__(self, service):
        self.service = service
        self.labels = {"service": service}
        resource = Resource.create({
            "service.name": service,
            "service.namespace": "blackbox",
            "service.instance.id": os.getenv("HOSTNAME", str(uuid4())),
            "deployment.environment.name": "local",
        })
        self.trace_provider = TracerProvider(resource=resource)
        self.log_provider = LoggerProvider(resource=resource)
        readers = []
        self.endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").rstrip("/")
        if self.endpoint:
            self.trace_provider.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=f"{self.endpoint}/v1/traces", timeout=3), schedule_delay_millis=1000,
            ))
            readers.append(PeriodicExportingMetricReader(
                OTLPMetricExporter(endpoint=f"{self.endpoint}/v1/metrics", timeout=3),
                export_interval_millis=5000, export_timeout_millis=4000,
            ))
            self.log_provider.add_log_record_processor(BatchLogRecordProcessor(
                OTLPLogExporter(endpoint=f"{self.endpoint}/v1/logs", timeout=3), schedule_delay_millis=1000,
            ))

        self.meter_provider = MeterProvider(resource=resource, metric_readers=readers)
        self.tracer = self.trace_provider.get_tracer("blackbox")
        self.meter = self.meter_provider.get_meter("blackbox")
        self.requests = self.meter.create_counter("blackbox_http_requests")
        self.duration = self.meter.create_histogram(
            "blackbox_http_duration_seconds", explicit_bucket_boundaries_advisory=BUCKETS,
        )
        self.in_flight = self.meter.create_up_down_counter("blackbox_http_inflight")
        proc = psutil.Process()
        proc.cpu_percent()
        self.meter.create_observable_gauge(
            "blackbox_process_cpu_cores", [lambda _: [Observation(proc.cpu_percent() / 100, self.labels)]],
        )
        self.meter.create_observable_gauge(
            "blackbox_process_memory_bytes", [lambda _: [Observation(proc.memory_info().rss, self.labels)]],
        )
        if self.endpoint:
            console = logging.StreamHandler()
            console.setFormatter(JsonFormatter(service))
            root = logging.getLogger()
            root.handlers = [console, LoggingHandler(level=logging.INFO, logger_provider=self.log_provider)]
            root.setLevel(logging.INFO)
            for namespace in ("httpx", "httpcore", "aiokafka"):
                logging.getLogger(namespace).setLevel(logging.WARNING)

    def instrument(self, app: FastAPI):
        @app.exception_handler(HTTPException)
        async def report_http_exception(request: Request, exception: HTTPException):
            request.state.error_detail = exception.detail
            return await http_exception_handler(request, exception)

        @app.middleware("http")
        async def collect(request: Request, call_next):
            url = request.url.path
            if url in ("/healthz", "/readyz") or url.startswith("/internal/"):
                return await call_next(request)
            started = time.perf_counter()
            self.in_flight.add(1, self.labels)
            status = 500
            try:
                response = await call_next(request)
                status = response.status_code
                context = trace.get_current_span().get_span_context()
                if self.service == "gateway" and context.is_valid:
                    response.headers["x-blackbox-trace"] = format(context.trace_id, "032x")
                return response
            finally:
                self.in_flight.add(-1, self.labels)
                route = getattr(request.scope.get("route"), "path", "unmatched")
                method = request.method if request.method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"} else "other"
                labels = {**self.labels, "route": route, "method": method, "status": str(status)}
                self.requests.add(1, labels)
                self.duration.record(time.perf_counter() - started, labels)
                if status >= 400:
                    reason = getattr(request.state, "error_detail", None)
                    message = reason if isinstance(reason, str) else "HTTP request failed"
                    logger.log(logging.ERROR if status >= 500 else logging.WARNING, message,
                               extra={"http_status": status, "route": route})

        FastAPIInstrumentor.instrument_app(
            app, tracer_provider=self.trace_provider, meter_provider=self.meter_provider,
            excluded_urls=r"/(?:healthz|readyz)(?:\?|$)|/internal/",
            exclude_spans=["receive", "send"],
        )
