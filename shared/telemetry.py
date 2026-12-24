"""Datadog traces and metrics.

Off unless DD_AGENT_HOST is set, so nothing here is needed to run the project.
The trace travels in Kafka message headers. One design is therefore one trace,
from the API through all five agents.
"""
import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager

ENABLED = bool(os.getenv("DD_AGENT_HOST"))

log = logging.getLogger("telemetry")


def init(service: str) -> None:
    """Call once, when the process starts."""
    if not ENABLED:
        return
    os.environ.setdefault("DD_SERVICE", service)
    from datadog import initialize
    from ddtrace import patch

    patch(httpx=True, logging=True)  # calls to Gemini, Figma and Vercel; trace ids in logs
    initialize(
        statsd_host=os.environ["DD_AGENT_HOST"], statsd_port=int(os.getenv("DD_DOGSTATSD_PORT", "8125")),
        statsd_constant_tags=[f"env:{os.getenv('DD_ENV', 'dev')}", f"service:{service}"],
    )
    log.info("sending traces and metrics to Datadog")


@contextmanager
def span(name: str, resource: str | None = None, parent: dict[str, str] | None = None, **tags) -> Iterator:
    """A step in the trace. `parent` holds the headers of the message that caused it."""
    if not ENABLED:
        yield None
        return
    from ddtrace.propagation.http import HTTPPropagator
    from ddtrace.trace import tracer

    if parent:
        context = HTTPPropagator.extract(parent)
        if context.trace_id:
            tracer.context_provider.activate(context)
    with tracer.trace(name, resource=resource) as current:
        for key, value in tags.items():
            current.set_tag(key, value)
        yield current


def headers() -> dict[str, str]:
    """The current trace, to send along with a message."""
    if not ENABLED:
        return {}
    from ddtrace.propagation.http import HTTPPropagator
    from ddtrace.trace import tracer

    result: dict[str, str] = {}
    if current := tracer.current_span():
        HTTPPropagator.inject(current.context, result)
    return result


def count(metric: str, value: float = 1, **tags) -> None:
    if ENABLED:
        from datadog import statsd

        statsd.increment(f"figma2deploy.{metric}", value, tags=[f"{k}:{v}" for k, v in tags.items()])


def record(metric: str, value: float, **tags) -> None:
    if ENABLED:
        from datadog import statsd

        statsd.histogram(f"figma2deploy.{metric}", value, tags=[f"{k}:{v}" for k, v in tags.items()])


@contextmanager
def timed(metric: str, **tags) -> Iterator[None]:
    started = time.monotonic()
    try:
        yield
    finally:
        record(metric, time.monotonic() - started, **tags)
