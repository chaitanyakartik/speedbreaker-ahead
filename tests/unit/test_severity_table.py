"""SPEC §11.7 Tier 1 severity table."""
import pytest

from sba.config import load_params
from sba.core.severity.table import advised_for, grade_of, qualifying, severity_table

P = load_params()
SV = P["severity"]


def hit(J, v_kmh, drive="D1", seq=1, detected=True):
    return {"drive_id": drive, "crossing_seq": seq, "t_ms": 0, "speed_mps": v_kmh / 3.6, "jolt_front": J,
            "jolt": J, "detected": detected}


def test_grade_edges():
    js = SV["J_star"]
    assert grade_of(js - 1e-9, SV) == 1
    assert grade_of(js, SV) == 2
    assert grade_of(SV["grade3_mult"] * js - 1e-9, SV) == 2
    assert grade_of(SV["grade3_mult"] * js, SV) == 3


def test_scaling_to_20_kmh_and_speed_range():
    # q = J * (20 / v): a 2.0 m/s2 jolt at 40 km/h scales to 1.0; at 10 km/h to 4.0
    assert qualifying([hit(2.0, 40.0)], P) == pytest.approx([1.0])
    assert qualifying([hit(2.0, 10.0)], P) == pytest.approx([4.0])
    assert qualifying([hit(2.0, 9.9), hit(2.0, 40.1), hit(2.0, 20, detected=False)], P) == []


def test_advised_speeds_by_grade():
    for J, grade, v in [(2.0, 1, 25), (4.0, 2, 15), (6.0, 3, 10)]:
        sev = severity_table("breaker", [hit(J, 20.0, "D1"), hit(J, 20.0, "D2")], P)
        assert sev["grade"] == grade and sev["q_mps2"] == pytest.approx(J)
        assert advised_for(sev, "confirmed") == (v, None)
        assert advised_for(sev, "unconfirmed") == (None, "not_confirmed")
        assert sev["method"] == "table" and sev["gamma_source"] == "default"


def test_median_of_q():
    sev = severity_table("breaker", [hit(2.0, 20), hit(4.0, 20, "D2"), hit(9.0, 20, "D3")], P)
    assert sev["q_mps2"] == pytest.approx(4.0) and sev["grade"] == 2 and sev["n_hits"] == 3


def test_too_few_hits():
    sev = severity_table("breaker", [hit(4.0, 20.0), hit(4.0, 50.0, "D2")], P)  # second hit out of range
    assert sev["grade"] == 2 and sev["n_hits"] == 1
    assert advised_for(sev, "confirmed") == (None, "too_few_hits")
    sev0 = severity_table("breaker", [], P)
    assert sev0["grade"] is None and sev0["q_mps2"] is None and advised_for(sev0, "confirmed")[0] is None
    assert sev0["reason"] == "too_few_hits"


def test_bump_unknown_never_gets_a_number():
    sev = severity_table("bump_unknown", [hit(4.0, 20.0), hit(4.0, 20.0, "D2"), hit(4.0, 20.0, "D3")], P)
    assert sev["grade"] == 2 and advised_for(sev, "confirmed") == (None, "not_breaker")
