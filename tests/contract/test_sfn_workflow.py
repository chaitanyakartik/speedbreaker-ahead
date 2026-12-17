"""The Step Functions Workflow adapter. moto's Step Functions does not run Lambda tasks (its history is canned and the
status stays RUNNING), so: start / idempotency on moto; the history -> step-list mapping on hand-written histories;
the run lifecycle against `sba.api.routes` with a small fake client."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aws_helpers import ACCOUNT, REGION, aws_ports, create_resources, create_state_machine, fake_aws_env  # noqa: E402

from sba.adapters.aws.sfn_workflow import SfnWorkflow, state_to_step, steps_from_history  # noqa: E402
from sba.core.model import drive_key, run_key  # noqa: E402
from sba.pipeline.definition import STEPS  # noqa: E402

ARN = f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:sba-pipeline"
DRIVE_A = "01JF0000000000000000000001"
DRIVE_B = "01JF0000000000000000000002"
T = dt.datetime(2026, 12, 19, 4, 0, 0, tzinfo=dt.timezone.utc)


def _ts(s: float):
    return T + dt.timedelta(seconds=s)


def ev(typ, s, **details):
    return {"type": typ, "timestamp": _ts(s), **details}


def entered(name, s):
    return ev("TaskStateEntered", s, stateEnteredEventDetails={"name": name, "input": "{}"})


def exited(name, s, out):
    return ev("TaskStateExited", s, stateExitedEventDetails={"name": name, "output": json.dumps(out)})


SUCCESS = [ev("ExecutionStarted", 0, executionStartedEventDetails={"input": "{}"}),
           entered("Detect", 0.1), ev("TaskScheduled", 0.1), ev("TaskSucceeded", 0.9),
           exited("Detect", 0.912, {"derived_prefix": "derived/x/", "summary": {"detections": 17}}),
           entered("Merge", 1.0), exited("Merge", 1.5, {"touched": ["hz_a"], "summary": {"hits": 2}}),
           entered("Publish", 1.6), exited("Publish", 1.8, {"summary": {"hazards": 3}}),
           entered("Finish", 1.9), exited("Finish", 2.0, {"summary": {"status": "done"}}),
           ev("ExecutionSucceeded", 2.1, executionSucceededEventDetails={"output": "{}"})]

FAILURE = [ev("ExecutionStarted", 0),
           entered("Detect", 0.1), exited("Detect", 0.5, {"summary": {"detections": 1}}),
           entered("Merge", 0.6), ev("TaskScheduled", 0.6),
           ev("TaskFailed", 0.9, taskFailedEventDetails={"error": "ConflictError", "cause": "version moved"}),
           entered("MarkFailed", 1.0),
           exited("MarkFailed", 1.2, {"summary": {"status": "failed", "error": {"Error": "ConflictError"}}}),
           ev("FailStateEntered", 1.3, stateEnteredEventDetails={"name": "Failed"}),
           ev("ExecutionFailed", 1.4, executionFailedEventDetails={"error": "States.TaskFailed",
                                                                    "cause": "pipeline step failed"})]


def test_state_names_map_to_steps():
    assert [state_to_step(n) for n in ("Detect", "Merge", "Publish", "Finish", "MarkFailed")] == \
        STEPS + ["mark_failed"]


def test_history_success_maps_to_local_shape():
    steps, err = steps_from_history(SUCCESS)
    assert err is None
    assert [s["name"] for s in steps] == STEPS
    assert all(s["status"] == "ok" for s in steps)
    assert steps[0] == {"name": "detect", "status": "ok", "ms": 812, "summary": {"detections": 17}}
    assert steps[1]["summary"] == {"hits": 2} and steps[3]["ms"] == 100


def test_history_failure_maps_to_local_shape():
    steps, err = steps_from_history(FAILURE)
    assert err == "ConflictError: version moved"
    by = {s["name"]: s for s in steps}
    assert by["detect"]["status"] == "ok"
    assert by["merge"] == {"name": "merge", "status": "failed", "ms": None,
                           "summary": {"error": "ConflictError: version moved"}}
    assert by["publish"]["status"] == "pending" and by["finish"]["status"] == "pending"
    assert steps[-1]["name"] == "mark_failed" and steps[-1]["status"] == "ok"


def test_history_running_and_execution_failure_without_task_event():
    steps, _ = steps_from_history(SUCCESS[:6])
    assert [s["status"] for s in steps] == ["ok", "running", "pending", "pending"]
    steps, err = steps_from_history(SUCCESS[:6] + [ev("ExecutionTimedOut", 900, executionTimedOutEventDetails={
        "error": "States.Timeout", "cause": "15 min"})])
    assert steps[1]["status"] == "failed" and err == "States.Timeout: 15 min"


# ---------------- moto: start + idempotency ----------------
@pytest.fixture
def moto_ports(tmp_path, monkeypatch):
    from moto import mock_aws

    fake_aws_env(monkeypatch, tmp_path)
    with mock_aws():
        create_resources()
        arn = create_state_machine()
        ports = aws_ports()
        ports.workflow = SfnWorkflow(ports, arn, region=REGION)
        yield ports


def test_start_on_moto(moto_ports):
    import boto3

    wf = moto_ports.workflow
    assert wf.kind == "stepfunctions"
    run_id = f"{DRIVE_A}-a1"
    assert wf.start(run_id, {"drive_id": DRIVE_A, "n_chunks": 2}) == run_id
    item = moto_ports.store.get(*run_key(run_id))
    assert item["status"] == "RUNNING" and item["drive_id"] == DRIVE_A
    assert [s["name"] for s in item["steps"]] == STEPS
    assert wf.execution_arn(run_id) == f"arn:aws:states:{REGION}:{ACCOUNT}:execution:sba-pipeline:{run_id}"
    assert moto_ports.store.get(*drive_key(DRIVE_A))["status"] == "processing"
    sfn = boto3.client("stepfunctions", region_name=REGION)
    execs = sfn.list_executions(stateMachineArn=wf.state_machine_arn)["executions"]
    assert [e["name"] for e in execs] == [run_id]
    assert wf.start(run_id, {"drive_id": DRIVE_A, "n_chunks": 2}) == run_id  # same name: same run, no new execution
    assert len(sfn.list_executions(stateMachineArn=wf.state_machine_arn)["executions"]) == 1
    st = wf.status(run_id)
    assert st["run_id"] == run_id and st["drive_id"] == DRIVE_A and st["status"] == "RUNNING"
    assert [s["name"] for s in st["steps"]] == STEPS  # moto's canned history names no real state
    assert "execution_arn" not in st and "execution_arn" not in item  # GET /v1/runs is public
    assert st["console_url"].startswith(f"https://{REGION}.console.aws.amazon.com/states/home?region={REGION}#")
    assert wf.is_running(run_id) is True
    assert wf.status("nope-a1") == {"run_id": "nope-a1", "status": "UNKNOWN", "steps": [], "console_url": None}
    assert wf.is_running("nope-a1") is False


def test_execution_input_carries_run_id(moto_ports):
    from botocore.stub import Stubber

    wf = moto_ports.workflow
    import boto3

    wf.sfn = boto3.client("stepfunctions", region_name=REGION)
    with Stubber(wf.sfn) as stub:
        run_id = f"{DRIVE_A}-a2"
        stub.add_response("start_execution", {"executionArn": wf.execution_arn(run_id), "startDate": T},
                          {"stateMachineArn": wf.state_machine_arn, "name": run_id,
                           "input": json.dumps({"drive_id": DRIVE_A, "n_chunks": 3, "run_id": run_id})})
        wf.start(run_id, {"drive_id": DRIVE_A, "n_chunks": 3})
        stub.assert_no_pending_responses()


def test_execution_already_exists_is_the_same_run(moto_ports):
    import boto3
    from botocore.stub import Stubber

    wf = moto_ports.workflow
    wf.sfn = boto3.client("stepfunctions", region_name=REGION)
    with Stubber(wf.sfn) as stub:
        stub.add_client_error("start_execution", service_error_code="ExecutionAlreadyExists",
                              service_message="exists", http_status_code=400)
        run_id = f"{DRIVE_A}-a1"
        assert wf.start(run_id, {"drive_id": DRIVE_A, "n_chunks": 1}) == run_id
    assert moto_ports.store.get(*run_key(run_id))["status"] == "RUNNING"


def test_start_failure_marks_run_and_drive_failed(moto_ports):
    import boto3
    from botocore.stub import Stubber

    wf = moto_ports.workflow
    wf.sfn = boto3.client("stepfunctions", region_name=REGION)
    with Stubber(wf.sfn) as stub:
        stub.add_client_error("start_execution", service_error_code="AccessDeniedException",
                              service_message="no", http_status_code=400)
        with pytest.raises(ClientError):
            wf.start(f"{DRIVE_A}-a1", {"drive_id": DRIVE_A, "n_chunks": 1})
    item = moto_ports.store.get(*run_key(f"{DRIVE_A}-a1"))
    assert item["status"] == "FAILED" and "AccessDeniedException" in item["error"]
    assert moto_ports.store.get(*drive_key(DRIVE_A))["status"] == "failed"


# ---------------- lifecycle through routes, with a fake Step Functions client ----------------
class FakeSfn:
    """Just enough of the Step Functions client: executions finish when the test says so."""

    def __init__(self):
        self.execs: dict[str, dict] = {}

    @staticmethod
    def _err(code):
        return ClientError({"Error": {"Code": code, "Message": code}}, "op")

    def start_execution(self, stateMachineArn, name, input):
        arn = stateMachineArn.replace(":stateMachine:", ":execution:") + ":" + name
        if arn in self.execs:
            raise self._err("ExecutionAlreadyExists")
        self.execs[arn] = {"executionArn": arn, "status": "RUNNING", "startDate": T, "input": json.loads(input),
                           "events": SUCCESS[:2]}
        return {"executionArn": arn, "startDate": T}

    def finish(self, run_id, ports, ok=True):
        """What the real chain does: the Finish (or MarkFailed) Lambda writes the drive, the execution ends."""
        from sba.pipeline import steps as S

        e = next(v for k, v in self.execs.items() if k.endswith(":" + run_id))
        e["status"], e["stopDate"] = ("SUCCEEDED" if ok else "FAILED"), _ts(3)
        e["events"] = SUCCESS if ok else FAILURE
        (S.finish if ok else S.mark_failed)({"drive_id": e["input"]["drive_id"], "run_id": run_id,
                                             "error": None if ok else "boom"}, ports)

    def describe_execution(self, executionArn):
        if executionArn not in self.execs:
            raise self._err("ExecutionDoesNotExist")
        return {k: v for k, v in self.execs[executionArn].items() if k not in ("events", "input")}

    def get_paginator(self, op):
        assert op == "get_execution_history"
        fake = self

        class P:
            def paginate(self, executionArn, reverseOrder=False):
                yield {"events": fake.execs[executionArn]["events"]}

        return P()


@pytest.fixture
def api(tmp_path, monkeypatch):
    from pipeline_helpers import fake_ports

    from sba.api import routes

    monkeypatch.setenv("SBA_WRITE_PASSCODE", "pw")
    monkeypatch.delenv("SBA_PASSCODE_PARAM", raising=False)
    ports = fake_ports(tmp_path)
    fake = FakeSfn()
    ports.workflow = SfnWorkflow(ports, ARN, client=fake)

    def call(method, path, body=None):
        st, _, out = routes.handle(method, path, {}, {"x-sba-passcode": "pw"},
                                   json.dumps(body).encode() if body is not None else b"", ports=ports)
        return st, json.loads(out)

    return ports, fake, call


def _upload(ports, call, drive_id, n=1):
    from pipeline_helpers import chunk_bytes

    st, _ = call("PUT", f"/v1/drives/{drive_id}", {"schema": "sba.drive/1", "drive_id": drive_id})
    assert st == 201
    for seq in range(n):
        ports.storage.put_bytes(f"raw/{drive_id}/chunk-{seq:05d}.json.gz", chunk_bytes(drive_id, seq),
                                "application/gzip")
    return call("POST", f"/v1/drives/{drive_id}/complete", {"n_chunks": n, "attempt": 1})


def test_finished_execution_never_marks_its_drive_failed(api):
    ports, fake, call = api
    st, out = _upload(ports, call, DRIVE_A)
    assert st == 202 and out["run_id"] == f"{DRIVE_A}-a1" and out["workflow"] == "stepfunctions"
    assert fake.execs[next(iter(fake.execs))]["input"] == {"drive_id": DRIVE_A, "n_chunks": 1,
                                                           "run_id": f"{DRIVE_A}-a1"}
    # while A runs, B's complete is refused (one pipeline run at a time)
    st, out = _upload(ports, call, DRIVE_B)
    assert st == 409 and out["error"]["code"] == "run_in_progress"
    fake.finish(f"{DRIVE_A}-a1", ports)
    # nobody polled A: B's next complete reconciles A's RUN item, and may answer one stale 409 ...
    st, out = call("POST", f"/v1/drives/{DRIVE_B}/complete", {"n_chunks": 1, "attempt": 1})
    assert st in (202, 409)
    assert ports.store.get(*run_key(f"{DRIVE_A}-a1"))["status"] == "SUCCEEDED"
    # ... the retry goes through, and A stays done (never "interrupted")
    st, out = call("POST", f"/v1/drives/{DRIVE_B}/complete", {"n_chunks": 1, "attempt": 1})
    assert st == 202
    assert ports.store.get(*drive_key(DRIVE_A))["status"] == "done"
    st, run = call("GET", f"/v1/runs/{DRIVE_A}-a1")
    assert st == 200 and run["status"] == "SUCCEEDED" and [s["status"] for s in run["steps"]] == ["ok"] * 4
    assert run["steps"][0]["summary"] == {"detections": 17} and run["error"] is None


def test_polled_run_reconciles_before_next_complete(api):
    ports, fake, call = api
    assert _upload(ports, call, DRIVE_A)[0] == 202
    st, run = call("GET", f"/v1/runs/{DRIVE_A}-a1")
    assert st == 200 and run["status"] == "RUNNING" and run["steps"][0]["status"] == "running"
    fake.finish(f"{DRIVE_A}-a1", ports, ok=False)
    st, run = call("GET", f"/v1/runs/{DRIVE_A}-a1")  # what push_drives and the phone do
    assert run["status"] == "FAILED" and run["error"] == "ConflictError: version moved"
    assert run["steps"][-1]["name"] == "mark_failed"
    assert ports.store.get(*run_key(f"{DRIVE_A}-a1"))["status"] == "FAILED"
    st, _ = _upload(ports, call, DRIVE_B)
    assert st == 202  # no stale 409 once the run was polled
    assert ports.store.get(*drive_key(DRIVE_A))["status"] == "failed"
    # the retry after a failure uses attempt + 1: a new execution
    st, out = call("POST", f"/v1/drives/{DRIVE_A}/complete", {"n_chunks": 1, "attempt": 2})
    assert st in (202, 409)  # B may still be running
    # the same attempt again is idempotent
    st, out = call("POST", f"/v1/drives/{DRIVE_B}/complete", {"n_chunks": 1, "attempt": 1})
    assert st == 202 and out["run_id"] == f"{DRIVE_B}-a1"


def test_start_crash_before_execution_is_interrupted(api):
    """A RUN item with no execution (the api Lambda died between the two writes) is not left blocking uploads."""
    ports, fake, call = api
    ports.store.put({"pk": f"RUN#{DRIVE_A}-a1", "sk": "META", "run_id": f"{DRIVE_A}-a1", "drive_id": DRIVE_A,
                     "status": "RUNNING", "steps": []})
    ports.store.update(*drive_key(DRIVE_A), set_={"status": "processing"})
    st, _ = _upload(ports, call, DRIVE_B)
    assert st == 202
    assert ports.store.get(*run_key(f"{DRIVE_A}-a1"))["status"] == "FAILED"


RETRIED = [ev("ExecutionStarted", 0),
           entered("Detect", 0.1), ev("TaskScheduled", 0.1),
           ev("TaskFailed", 0.2, taskFailedEventDetails={"error": "Lambda.ServiceException", "cause": "blip"}),
           ev("TaskScheduled", 2.2), ev("TaskSucceeded", 2.5),
           exited("Detect", 2.6, {"summary": {"detections": 3}})]


def test_history_retried_step_counts_as_ok():
    steps, err = steps_from_history(RETRIED)
    assert steps[0] == {"name": "detect", "status": "ok", "ms": 2500, "summary": {"detections": 3}}
    assert err is None


def test_aborted_execution_leaves_drive_failed(api):
    ports, fake, call = api
    assert _upload(ports, call, DRIVE_A)[0] == 202
    e = next(iter(fake.execs.values()))
    e["status"], e["stopDate"] = "ABORTED", _ts(9)  # no Lambda ran MarkFailed
    e["events"] = SUCCESS[:2] + [ev("ExecutionAborted", 9, executionAbortedEventDetails={})]
    st, run = call("GET", f"/v1/runs/{DRIVE_A}-a1")
    assert run["status"] == "ABORTED" and run["steps"][0]["status"] == "failed"
    d = ports.store.get(*drive_key(DRIVE_A))
    assert d["status"] == "failed" and d["run_id"] == f"{DRIVE_A}-a1"
    # a drive already finished by MarkFailed is left as MarkFailed wrote it
    fake.finish(f"{DRIVE_A}-a1", ports, ok=False)
    ports.store.update(*drive_key(DRIVE_A), set_={"error": "boom"})
    call("GET", f"/v1/runs/{DRIVE_A}-a1")
    assert ports.store.get(*drive_key(DRIVE_A))["error"] == "boom"


def test_young_run_without_execution_counts_as_running(api):
    """Between start's RUN put and StartExecution (or a describe lag) a run is not 'interrupted'."""
    import time

    ports, fake, call = api
    ports.store.put({"pk": f"RUN#{DRIVE_A}-a1", "sk": "META", "run_id": f"{DRIVE_A}-a1", "drive_id": DRIVE_A,
                     "status": "RUNNING", "started_at": int(time.time() * 1000), "steps": []})
    assert ports.workflow.is_running(f"{DRIVE_A}-a1") is True
    st, out = _upload(ports, call, DRIVE_B)
    assert st == 409 and out["error"]["run_id"] == f"{DRIVE_A}-a1"
