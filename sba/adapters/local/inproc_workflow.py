"""Workflow port, local: runs `sba.pipeline.definition.STEPS` in-process (STACK-LOCAL §5).

- `inproc`: a background thread (or inline when `sync=True`, as in tests via SBA_WORKFLOW_SYNC=1).
- `deferred`: only marks the drive `uploaded`; `make process DRIVE=...` runs it on the laptop later.
The RUN#<run_id> item is written step by step, so the UI shows the same step list as the AWS graph. Starting a run name
that already exists returns it unchanged (idempotent `<drive_id>-a<attempt>`). Runs are serialised by one lock.
"""
from __future__ import annotations

import logging
import threading
import time
import traceback

from sba.core.model import run_key
from sba.pipeline import steps as S
from sba.pipeline.definition import FAILURE_STEP, STEPS

log = logging.getLogger("sba.workflow")
_RUN_LOCK = threading.Lock()
_ACTIVE: set[str] = set()  # run ids executing in this process (a RUNNING item not in here was interrupted)


def is_active(run_id: str) -> bool:
    return run_id in _ACTIVE


def _now_ms() -> int:
    return int(time.time() * 1000)


def _put_run(ports, run: dict) -> None:
    pk, sk = run_key(run["run_id"])
    ports.store.put({"pk": pk, "sk": sk, **run})


def run_pipeline(ports, drive_id: str, run_id: str, input: dict | None = None) -> dict:
    """Run every step for one drive, writing the RUN item as it goes. Any failure runs `mark_failed`.
    Returns the final run record (status SUCCEEDED or FAILED) with `event` (the merged step outputs)."""
    _ACTIVE.add(run_id)
    try:
        return _run_pipeline(ports, drive_id, run_id, input)
    finally:
        _ACTIVE.discard(run_id)


def _run_pipeline(ports, drive_id: str, run_id: str, input: dict | None) -> dict:
    with _RUN_LOCK:
        event = {**(input or {}), "drive_id": drive_id, "run_id": run_id}
        run = {"run_id": run_id, "drive_id": drive_id, "status": "RUNNING", "started_at": _now_ms(),
               "ended_at": None, "error": None,
               "steps": [{"name": n, "status": "pending", "ms": None, "summary": None} for n in STEPS]}
        _put_run(ports, run)
        try:
            S.set_drive(ports, drive_id, status="processing", run_id=run_id)
            for st in run["steps"]:
                st["status"] = "running"
                _put_run(ports, run)
                t0 = time.perf_counter()
                out = S.HANDLERS[st["name"]](event, ports) or {}
                st["ms"] = int((time.perf_counter() - t0) * 1000)
                st["status"] = "ok"
                st["summary"] = out.get("summary")
                event.update({k: v for k, v in out.items() if k != "summary"})
                event.setdefault("summaries", {})[st["name"]] = out.get("summary")
                _put_run(ports, run)
            run["status"] = "SUCCEEDED"
        except Exception as e:  # every step's failure routes to mark_failed
            log.error("run %s failed: %s", run_id, traceback.format_exc())
            msg = f"{type(e).__name__}: {e}"
            for st in run["steps"]:
                if st["status"] == "running":
                    st["status"] = "failed"
                    st["summary"] = {"error": msg}
                    if isinstance(e, S.MissingChunks):
                        st["summary"]["missing"] = e.missing
            run["status"] = "FAILED"
            run["error"] = msg
            event["error"] = msg
            try:
                out = S.HANDLERS[FAILURE_STEP](event, ports)
                run["steps"].append({"name": FAILURE_STEP, "status": "ok", "ms": 0, "summary": out.get("summary")})
            except Exception as e2:  # pragma: no cover - the store itself is broken
                run["steps"].append({"name": FAILURE_STEP, "status": "failed", "ms": 0,
                                     "summary": {"error": f"{type(e2).__name__}: {e2}"}})
        run["ended_at"] = _now_ms()
        _put_run(ports, run)
        return {**run, "event": event}


class InprocWorkflow:
    def __init__(self, ports, mode: str = "inproc", sync: bool = False):
        if mode not in ("inproc", "deferred"):
            raise NotImplementedError(f"SBA_WORKFLOW={mode} has no local adapter (stepfunctions is AWS, W5)")
        self.ports = ports
        self.mode = mode
        self.sync = sync
        self.kind = mode

    def start(self, name: str, input: dict) -> str:
        """`name` is the run id (`<drive_id>-a<attempt>`); the same name twice returns the same run."""
        pk, sk = run_key(name)
        drive_id = input["drive_id"]
        if self.ports.store.get(pk, sk) is not None:
            return name
        if self.mode == "deferred":
            run = {"pk": pk, "sk": sk, "run_id": name, "drive_id": drive_id, "status": "DEFERRED",
                   "started_at": _now_ms(), "ended_at": None, "error": None,
                   "steps": [{"name": n, "status": "pending", "ms": None, "summary": None} for n in STEPS]}
            if self.ports.store.put(run, if_absent=True):
                S.set_drive(self.ports, drive_id, status="uploaded", run_id=name)
            return name
        claimed = self.ports.store.put({"pk": pk, "sk": sk, "run_id": name, "drive_id": drive_id,
                                        "status": "RUNNING", "started_at": _now_ms(), "ended_at": None,
                                        "error": None, "steps": [{"name": n, "status": "pending", "ms": None,
                                                                  "summary": None} for n in STEPS]},
                                       if_absent=True)
        if not claimed:
            return name
        _ACTIVE.add(name)  # active from the moment it is claimed, so `complete` sees it as RUNNING
        if self.sync:
            run_pipeline(self.ports, drive_id, name, input)
        else:
            threading.Thread(target=run_pipeline, args=(self.ports, drive_id, name, input), daemon=True,
                             name=f"sba-run-{name}").start()
        return name

    def is_running(self, run_id: str) -> bool:
        return is_active(run_id)

    def status(self, run_id: str) -> dict:
        it = self.ports.store.get(*run_key(run_id))
        if it is None:
            return {"run_id": run_id, "status": "UNKNOWN", "steps": [], "console_url": None}
        out = {k: v for k, v in it.items() if k not in ("pk", "sk")}
        out["console_url"] = None
        return out
