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
