"""OpenTelemetry tracing (minimal, dependency-driven).

The SDK is always configured with a service-name resource so apps can be
correlated across services. Exporters are only attached when the standard
`OTEL_EXPORTER_OTLP_ENDPOINT` variable is set — otherwise spans are
dropped (no exporter, zero overhead concerns in dev/test).
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from synkra_civic.shared.config import Settings


def setup_tracing(app: FastAPI, settings: Settings) -> None:
    resource = Resource.create(
        {"service.name": "synkra-civic-backend", "deployment.environment": settings.environment}
    )
    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)

    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        # Imported lazily so the gRPC/protobuf stack is only needed when an
        # exporter is actually configured.
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.export import ConsoleSpanExporter as _Fallback

        try:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

            exporter: object = OTLPSpanExporter(endpoint=endpoint)
        except ImportError:  # exporter package not installed — fall back to console
            exporter = _Fallback()

        provider.add_span_processor(BatchSpanProcessor(exporter))  # type: ignore[arg-type]

    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
