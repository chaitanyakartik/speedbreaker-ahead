"""SPEC §13.4 matching and the Wilson interval."""
from hypothesis import given, settings
from hypothesis import strategies as st

from sba.eval.match import greedy_pairs, match_pass
from sba.eval.metrics import summarise, wilson


def test_wilson_known_value():
    lo, hi = wilson(24, 30)  # SPEC §18.3 quotes 0.63-0.90 for 24/30
    assert round(lo, 2) == 0.63 and round(hi, 2) == 0.90
    assert wilson(0, 0) == (None, None)


def test_match_rules():
    labels = [{"t_ms": 10_000, "class": "breaker"}, {"t_ms": 20_000, "class": "other"},
              {"t_ms": 30_000, "class": "breaker"}, {"t_ms": 40_000, "class": "pothole"}]
    dets = [{"t_ms": 10_400, "class": "breaker"}, {"t_ms": 10_100, "class": "breaker"},  # duplicate -> 1 fp
            {"t_ms": 20_300, "class": "breaker"},  # on other -> separate
            {"t_ms": 31_500, "class": "breaker"},  # 1.5 s: miss at 1.0, hit at 2.0
            {"t_ms": 40_100, "class": "breaker"},  # on a pothole -> fp
            {"t_ms": 50_000, "class": "bump_unknown"}]  # not scored
    m1 = match_pass(dets, labels, 1.0)
    assert (m1["tp"], m1["fp"], m1["fn"], m1["on_other"], m1["n_detections"]) == (1, 3, 1, 1, 5)
    tp_row = [r for r in m1["rows"] if r["outcome"] == "tp"][0]
    assert tp_row["t_ms"] == 10_100  # greedy by smallest gap
    m2 = match_pass(dets, labels, 2.0)
    assert (m2["tp"], m2["fp"], m2["fn"]) == (2, 2, 0)
    s = summarise([m1])
    assert s["precision"]["k"] == 1 and s["precision"]["n"] == 4 and s["recall"]["n"] == 2


@settings(max_examples=60, deadline=None)
@given(st.lists(st.integers(0, 20_000), max_size=12), st.lists(st.integers(0, 20_000), max_size=12))
def test_greedy_is_one_to_one_and_within_tol(dts, lts):
    pairs = greedy_pairs(dts, lts, 1.0)
    assert len({i for i, _, _ in pairs}) == len(pairs) == len({j for _, j, _ in pairs})
    assert all(abs(dts[i] - lts[j]) <= 1000 for i, j, _ in pairs)
