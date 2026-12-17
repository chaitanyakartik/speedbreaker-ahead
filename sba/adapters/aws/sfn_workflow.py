"""Workflow port on AWS Step Functions (STACK-LOCAL §5, AWS-MIGRATION §3.1). The twin of `InprocWorkflow`:

- `start(name, input)`: writes the `RUN#<name>` item (status RUNNING, the same pending step list) with if_absent, sets
  the drive to `processing`, then StartExecution with execution name = run id (`<drive_id>-a<attempt>`) and input
  `{**input, drive_id, run_id}`. A run whose item already exists returns unchanged; `ExecutionAlreadyExists` is treated
  as the same run. If StartExecution fails, the run and the drive are marked failed and the error is raised.
- `status(run_id)`: DescribeExecution + GetExecutionHistory mapped to the local runner's shape
  `{"run_id","drive_id","status","started_at","ended_at","error","steps":[{"name","status","ms","summary"}],
  "console_url"}`; state names `Detect`, `MarkFailed` map to `detect`, `mark_failed`. A terminal status is written back
  to the RUN item (reconciliation), since no Lambda step writes it.
- `is_running(run_id)`, read by `sba.api.routes._running_runs`: True while the execution runs. routes marks a RUNNING
  item whose `is_running` is False as interrupted (FAILED, drive failed), so for an execution that has ended this
  reconciles the item first and still answers True for that one scan: the caller then sees at most one stale 409, never
  a finished drive marked failed. False only when no execution exists and the run is over a minute old
  (StartExecution never happened). A run that ended other than SUCCEEDED leaves its drive `failed`.
"""
from __future__ import annotations

import json
import re
import time

from sba.core.model import drive_key, run_key
from sba.pipeline import steps as S
from sba.pipeline.definition import FAILURE_STEP, STEPS

TERMINAL = ("SUCCEEDED", "FAILED", "TIMED_OUT", "ABORTED")
START_GRACE_MS = 60_000


def state_to_step(state_name: str) -> str:
    """CDK state name -> pipeline step name: `Detect` -> `detect`, `MarkFailed` -> `mark_failed`."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", state_name).lower()


def _ms(ts) -> int | None:
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        return int(ts * 1000) if ts < 1e11 else int(ts)
    return int(ts.timestamp() * 1000)


def _pending_steps() -> list[dict]:
    return [{"name": n, "status": "pending", "ms": None, "summary": None} for n in STEPS]


def steps_from_history(events: list[dict]) -> tuple[list[dict], str | None]:
    """The local runner's step list from a Step Functions execution history (oldest first), and the error text."""
    steps = _pending_steps()
    by_name = {s["name"]: s for s in steps}
    entered: dict[str, int | None] = {}
    current: str | None = None
    error: str | None = None
    for ev in events:
        typ = ev.get("type", "")
        if typ.endswith("StateEntered"):
            name = state_to_step((ev.get("stateEnteredEventDetails") or {}).get("name", ""))
            if name not in by_name and name != FAILURE_STEP:
                continue
            if name not in by_name:
                by_name[name] = {"name": name, "status": "pending", "ms": None, "summary": None}
                steps.append(by_name[name])
            by_name[name]["status"] = "running"
            entered[name] = _ms(ev.get("timestamp"))
            current = name
        elif typ.endswith("StateExited"):
            d = ev.get("stateExitedEventDetails") or {}
            name = state_to_step(d.get("name", ""))
            st = by_name.get(name)
            if st is None:
                continue
            t0, t1 = entered.get(name), _ms(ev.get("timestamp"))
            st["ms"] = t1 - t0 if t0 is not None and t1 is not None else None
            if st["status"] != "failed":
                st["status"] = "ok"
                try:
                    out = json.loads(d.get("output") or "null")
                except ValueError:
                    out = None
                st["summary"] = out.get("summary") if isinstance(out, dict) else None
            if current == name:
                current = None
        elif typ in ("TaskSucceeded", "LambdaFunctionSucceeded"):
            if current and current in by_name and by_name[current]["status"] == "failed":
                by_name[current]["status"] = "running"  # a Retry of the same state succeeded
                by_name[current]["summary"] = None
                error = None
        elif typ in ("TaskFailed", "LambdaFunctionFailed", "TaskTimedOut", "LambdaFunctionTimedOut",
                     "TaskStartFailed", "LambdaFunctionStartFailed", "TaskSubmitFailed"):
            d = next((v for k, v in ev.items() if k.endswith("EventDetails") and isinstance(v, dict)), {})
            msg = f"{d.get('error', typ)}: {d.get('cause', '')}".rstrip(": ")
            if current and current in by_name:
                by_name[current]["status"] = "failed"
                by_name[current]["summary"] = {"error": msg}
            error = error or msg
        elif typ in ("ExecutionFailed", "ExecutionTimedOut", "ExecutionAborted"):
            d = next((v for k, v in ev.items() if k.endswith("EventDetails") and isinstance(v, dict)), {})
            msg = f"{d.get('error', typ)}: {d.get('cause', '')}".rstrip(": ")
            error = error or msg
            if current and current in by_name and by_name[current]["status"] == "running":
                by_name[current]["status"] = "failed"
                by_name[current]["summary"] = {"error": msg}
    return steps, error


def console_url(execution_arn: str) -> str:
    region = execution_arn.split(":")[3]
    return (f"https://{region}.console.aws.amazon.com/states/home?region={region}"
            f"#/v2/executions/details/{execution_arn}")


class SfnWorkflow:
    kind = "stepfunctions"

    def __init__(self, ports, state_machine_arn: str, region: str | None = None, client=None):
        """The ARN is checked on first use, not here: the pipeline step Lambdas build the same ports
        (SBA_WORKFLOW=stepfunctions) without SBA_PIPELINE_ARN, and never start or read a run."""
        self.ports = ports
        self.state_machine_arn = state_machine_arn or ""
        self.region = region
        self._client = client

    @property
    def sfn(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("stepfunctions", region_name=self.region or self._arn().split(":")[3])
        return self._client

    @sfn.setter
    def sfn(self, client):
        self._client = client

    def _arn(self) -> str:
        if ":stateMachine:" not in self.state_machine_arn:
            raise ValueError("SBA_WORKFLOW=stepfunctions needs the pipeline state machine ARN (SBA_PIPELINE_ARN)")
        return self.state_machine_arn

    def execution_arn(self, run_id: str) -> str:
        return self._arn().replace(":stateMachine:", ":execution:", 1) + ":" + run_id

    @staticmethod
    def _code(e) -> str:
        return e.response.get("Error", {}).get("Code", "")

    def start(self, name: str, input: dict) -> str:
        """`name` is the run id (`<drive_id>-a<attempt>`); the same name twice returns the same run."""
        from botocore.exceptions import ClientError

        pk, sk = run_key(name)
        drive_id = input["drive_id"]
        store = self.ports.store
        if store.get(pk, sk) is not None:
            return name
        self._arn()  # fail before writing anything if SBA_PIPELINE_ARN is missing
        run = {"pk": pk, "sk": sk, "run_id": name, "drive_id": drive_id, "status": "RUNNING",
               "started_at": int(time.time() * 1000), "ended_at": None, "error": None, "steps": _pending_steps()}
        if not store.put(run, if_absent=True):
            return name
        S.set_drive(self.ports, drive_id, status="processing", run_id=name)
        try:
            self.sfn.start_execution(stateMachineArn=self.state_machine_arn, name=name,
                                     input=json.dumps({**input, "drive_id": drive_id, "run_id": name}))
        except ClientError as e:
            if self._code(e) != "ExecutionAlreadyExists":
                msg = f"StartExecution failed: {self._code(e)}"
                store.put({**run, "status": "FAILED", "error": msg, "ended_at": int(time.time() * 1000)})
                S.set_drive(self.ports, drive_id, status="failed", run_id=name, error=msg)
                raise
        return name

    def _describe(self, run_id: str) -> dict | None:
        from botocore.exceptions import ClientError

        try:
            return self.sfn.describe_execution(executionArn=self.execution_arn(run_id))
        except ClientError as e:
            if self._code(e) == "ExecutionDoesNotExist":
                return None
            raise

    def _history(self, arn: str) -> list[dict]:
        events = []
        for page in self.sfn.get_paginator("get_execution_history").paginate(executionArn=arn, reverseOrder=False):
            events.extend(page.get("events") or [])
        return events

    def _view(self, run_id: str, desc: dict) -> dict:
        arn = desc["executionArn"]
        steps, error = steps_from_history(self._history(arn))
        status = desc["status"]
        if status == "FAILED" and not error:
            error = f"{desc.get('error', 'States.Failed')}: {desc.get('cause', '')}".rstrip(": ")
        item = self.ports.store.get(*run_key(run_id)) or {}
        drive_id = item.get("drive_id") or run_id.rsplit("-a", 1)[0]
        return {"run_id": run_id, "drive_id": drive_id, "status": status,
                "started_at": _ms(desc.get("startDate")), "ended_at": _ms(desc.get("stopDate")),
                "error": error if status != "SUCCEEDED" else None, "steps": steps,
                "console_url": console_url(arn)}

    def _reconcile(self, view: dict) -> None:
        """Write a terminal status back to the RUN item (no Lambda step writes it). A run that ended other than
        SUCCEEDED (ABORTED, TIMED_OUT, or MarkFailed itself failing) while its drive still says `processing` under
        this run id leaves the drive `failed`, so it can be retried with attempt + 1."""
        if view["status"] not in TERMINAL:
            return
        pk, sk = run_key(view["run_id"])
        cur = self.ports.store.get(pk, sk)
        rec = {k: v for k, v in view.items() if k != "console_url"}
        if cur is None or any(cur.get(k) != v for k, v in rec.items()):
            self.ports.store.put({**(cur or {}), "pk": pk, "sk": sk, **rec})
        if view["status"] != "SUCCEEDED":
            drive = self.ports.store.get(*drive_key(view["drive_id"])) or {}
            if drive.get("status") == "processing" and drive.get("run_id") == view["run_id"]:
                S.set_drive(self.ports, view["drive_id"], status="failed", run_id=view["run_id"],
                            error=view.get("error") or f"execution {view['status']}")

    def status(self, run_id: str) -> dict:
        desc = self._describe(run_id)
        if desc is None:
            it = self.ports.store.get(*run_key(run_id))
            if it is None:
                return {"run_id": run_id, "status": "UNKNOWN", "steps": [], "console_url": None}
            out = {k: v for k, v in it.items() if k not in ("pk", "sk")}
            out["console_url"] = None
            return out
        view = self._view(run_id, desc)
        self._reconcile(view)
        return view

    def is_running(self, run_id: str) -> bool:
        desc = self._describe(run_id)
        if desc is None:
            # Between `start`'s RUN put and StartExecution (or a describe lag) the run is young: still running.
            it = self.ports.store.get(*run_key(run_id)) or {}
            return int(time.time() * 1000) - int(it.get("started_at") or 0) < START_GRACE_MS
        if desc["status"] == "RUNNING":
            return True
        self._reconcile(self._view(run_id, desc))
        return True  # see the module docstring: reconciled now, the next scan no longer sees it RUNNING
