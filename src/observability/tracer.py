"""OpenTelemetry spans for pipeline nodes, tool calls and actions.

Attributes are ids, categories and numbers only: never ticket text, customer data or
exception messages.
"""

import json
from collections.abc import Mapping
from contextlib import contextmanager

from langgraph.errors import GraphBubbleUp
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.trace import StatusCode


class JsonlExporter(SpanExporter):
    def __init__(self, path: str):
        self.path = path

    def export(self, spans) -> SpanExportResult:
        with open(self.path, "a") as handle:
            for span in spans:
                handle.write(json.dumps({
                    "name": span.name, "trace_id": f"{span.context.trace_id:032x}",
                    "start_ns": span.start_time,
                    "duration_ms": (span.end_time - span.start_time) / 1e6,
                    "ok": span.status.status_code != StatusCode.ERROR,
                    "attributes": dict(span.attributes),
                }) + "\n")
        return SpanExportResult.SUCCESS


class Tracer:
    def __init__(self, exporters: list[SpanExporter] = (), batched: list[SpanExporter] = ()):
        provider = TracerProvider()  # private: never touches the global provider
        for exporter in exporters:
            provider.add_span_processor(SimpleSpanProcessor(exporter))
        for exporter in batched:  # network exporters must not hold up an incident
            provider.add_span_processor(BatchSpanProcessor(exporter))
        self._tracer = provider.get_tracer("sentineloms")

    @contextmanager
    def span(self, name: str, **attributes):
        with self._tracer.start_as_current_span(
                name, record_exception=False, set_status_on_exception=False) as span:
            span.set_attributes({k: v for k, v in attributes.items() if v is not None})
            try:
                yield span
            except GraphBubbleUp:  # a pause for approval, not a failure
                raise
            except BaseException:
                span.set_status(StatusCode.ERROR)
                raise


def build_tracer(env: Mapping[str, str]) -> Tracer:
    batched = []
    if env.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        batched.append(OTLPSpanExporter())  # reads the endpoint from the environment
    return Tracer([JsonlExporter(env.get("SENTINEL_TRACE_FILE", "traces.jsonl"))], batched)
