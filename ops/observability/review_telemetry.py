"""Docker observability profile; export only timing, operation names and counters."""
import asyncio
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from time import monotonic

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Histogram
from temporalio.contrib.opentelemetry import TracingInterceptor

calls = Counter("review_llm_calls", "Provider call attempts", ["outcome"])
latency = Histogram("review_llm_duration_seconds", "Provider call duration")
initialized = False


def tracing():
    global initialized
    if not initialized:
        provider = TracerProvider(resource=Resource.create({"service.name": os.environ["OTEL_SERVICE_NAME"]}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(), schedule_delay_millis=300))
        trace.set_tracer_provider(provider)
        initialized = True
    return TracingInterceptor()


def instrument_api(app, get_client, queue, namespace):
    from fastapi.responses import Response
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

    tracing()
    FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health,ready")

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        try:
            async with asyncio.timeout(3):
                client = await get_client()
                response = await client.workflow_service.describe_task_queue(
                    DescribeTaskQueueRequest(namespace=namespace, task_queue=TaskQueue(name=queue),
                                             api_mode=1, task_queue_types=[1], report_stats=True),
                    timeout=timedelta(seconds=2))
                by_version = response.versions_info
                if "" not in by_version or 1 not in by_version[""].types_info:
                    raise RuntimeError("Queue stats unavailable")
                stats = by_version[""].types_info[1].stats
                age = stats.approximate_backlog_age.ToTimedelta().total_seconds()
            return Response(f"review_queue_oldest_wait_seconds {age}\n"
                            f"review_queue_depth {stats.approximate_backlog_count}\n", media_type="text/plain")
        except Exception:
            return Response("Queue metrics unavailable", status_code=503)


@asynccontextmanager
async def model_call(attempt, model):
    with trace.get_tracer("contract-review").start_as_current_span("llm.chat") as span:
        span.set_attribute("gen_ai.request.model", model)
        span.set_attribute("temporal.activity.attempt", attempt)
        started = monotonic()
        try:
            yield
        except Exception:
            calls.labels("error").inc()
            raise
        else:
            calls.labels("success").inc()
        finally:
            latency.observe(monotonic() - started)
