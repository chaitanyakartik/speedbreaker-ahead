"""One thin Lambda entry per pipeline step (STACK-LOCAL §2). Same `sba` code as the laptop.

Each handler is `handler(event, context) -> dict` and delegates to `sba.pipeline.steps`. Ports come from the
environment (SBA_STORAGE=s3, SBA_STORE=dynamodb inside Lambda; the AWS adapters are work package W5).
"""
from __future__ import annotations

_PORTS = None


def _ports():
    global _PORTS
    if _PORTS is None:
        from sba.config import make_ports
        _PORTS = make_ports()
    return _PORTS


def _run(step: str, event: dict) -> dict:
    from sba.pipeline import steps
    out = getattr(steps, step)(event, _ports()) or {}
    # Step Functions (payload_response_only) replaces the state with the task's output, so carry the event forward
    # (drive_id, run_id, keys) the way the local runner does.
    return {**event, **out}


def detect(event, context=None):
    return _run("detect", event)


def merge(event, context=None):
    return _run("merge", event)


def publish(event, context=None):
    return _run("publish", event)


def finish(event, context=None):
    return _run("finish", event)


def mark_failed(event, context=None):
    return _run("mark_failed", event)


def scipy_smoke(event=None, context=None):
    """First-deploy check (AWS-MIGRATION §7): the zip imports scipy.signal on the Lambda runtime."""
    import numpy
    import scipy
    import scipy.signal  # noqa: F401
    return {"numpy": numpy.__version__, "scipy": scipy.__version__}
