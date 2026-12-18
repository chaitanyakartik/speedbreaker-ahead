"""The hand-written Step Functions chain equals sba.pipeline.definition.STEPS (STACK-LOCAL §0 rule 2, §10 Chain).

Reads the template written by `make synth-cdk` (infra/cdk.out). Skipped, with a reason, when it has not been run."""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "infra" / "cdk.out" / "SbaCompute.template.json"


def _definition(template: dict) -> dict:
    sms = [r for r in template["Resources"].values() if r["Type"] == "AWS::StepFunctions::StateMachine"]
    assert len(sms) == 1
    d = sms[0]["Properties"]["DefinitionString"]
    if isinstance(d, dict) and "Fn::Join" in d:
        d = "".join(p if isinstance(p, str) else "TOKEN" for p in d["Fn::Join"][1])
    return json.loads(d)


@pytest.mark.skipif(not TEMPLATE.exists(), reason="run `make synth-cdk` first (needs node + the infra group)")
def test_cdk_chain_matches_pipeline_definition():
    from sba.pipeline.definition import STEPS

    d = _definition(json.loads(TEMPLATE.read_text()))
    order, name = [], d["StartAt"]
    while name and d["States"][name]["Type"] == "Task":
        order.append(name)
        name = d["States"][name].get("Next")
    assert [n.lower() for n in order] == list(STEPS)
    for n in order:
        catches = d["States"][n].get("Catch", [])
        assert catches and catches[0]["Next"] == "MarkFailed" and "States.ALL" in catches[0]["ErrorEquals"]
    assert d["States"]["MarkFailed"]["Next"] == "Failed"


def _api_statements(template: dict) -> list[dict]:
    out = []
    for k, r in template["Resources"].items():
        if r["Type"] == "AWS::IAM::Policy" and k.startswith("ApiRole"):
            out += r["Properties"]["PolicyDocument"]["Statement"]
    return out


def _flat(v) -> str:
    return json.dumps(v)


@pytest.mark.skipif(not TEMPLATE.exists(), reason="run `make synth-cdk` first (needs node + the infra group)")
def test_api_role_grants_ssm_params_and_read_paths():
    """The api role can read the three SSM parameters BY NAME (an ARN ending in ':parameter' matches nothing), the
    derived files (drive detail) and the public packs/voice files (CONTRACTS §14)."""
    t = json.loads(TEMPLATE.read_text())
    sts = _api_statements(t)
    ssm = [s for s in sts if s["Action"] == "ssm:GetParameter"]
    assert len(ssm) == 1
    res = _flat(ssm[0]["Resource"])
    for p in ("parameter/sba/write-passcode", "parameter/sba/login", "parameter/sba/auth-secret"):
        assert p in res, p
    reads = _flat([s["Resource"] for s in sts if "s3:GetObject*" in s["Action"]])
    for suffix in ("/raw/*", "/derived/*", "/packs/*", "/voice/*"):
        assert suffix in reads, suffix
    env = [r for k, r in t["Resources"].items() if r["Type"] == "AWS::Lambda::Function" and k.startswith("Api")]
    v = env[0]["Properties"]["Environment"]["Variables"]
    assert v["SBA_LOGIN_PARAM"] == "/sba/login" and v["SBA_AUTH_SECRET_PARAM"] == "/sba/auth-secret"
