"""SPEC §10.8 Tier 1 count trust."""
import math

from sba.config import load_params
from sba.core.trust.count import DAY_MS, decay, fold_count, read_s, read_state, state_of
from sba.core.trust.fold import finalize

P = load_params()
T0 = 1_797_530_000_000


def mk(drive, outcome, t=T0, seq=1, speed=8.0, acc=5.0):
    return {"hazard_id": "hz_x", "drive_id": drive, "crossing_seq": seq, "t_ms": t, "speed_mps": speed,
            "gps_acc_m": acc, "detected": outcome == "hit", "jolt_front": 4.0 if outcome == "hit" else None,
            "jolt": 4.0}


# The worked sequence, SPEC §10.8 (each pass from a different drive on the same day)
WORKED = [("hit", 1, "unconfirmed"), ("hit", 2, "confirmed"), ("hit", 3, "confirmed"), ("hit", 4, "confirmed"),
          ("hit", 4, "confirmed"), ("clean", 3, "confirmed"), ("clean", 2, "confirmed"), ("clean", 1, "fading"),
          ("clean", 0, "candidate"), ("clean", -1, "candidate"), ("clean", -2, "retired")]


def test_worked_sequence_exactly():
    passes = [mk(f"D{i:02d}", oc) for i, (oc, _, _) in enumerate(WORKED)]  # same t: ordered by drive_id
    for k in range(1, len(WORKED) + 1):
        res, fin = fold_count(passes[:k], P)
        oc, s, st = WORKED[k - 1]
        assert res[-1]["outcome"] == oc
        assert fin["s"] == s, (k, fin)
        assert fin["state"] == st, (k, fin)


def test_worked_sequence_same_day_spacing():
    # one pass per 30 min across one day: decay negligible, states identical
    passes = [mk(f"D{i:02d}", oc, t=T0 + i * 1_800_000) for i, (oc, _, _) in enumerate(WORKED)]
    for k in range(1, len(WORKED) + 1):
        _, fin = fold_count(passes[:k], P)
        assert fin["state"] == WORKED[k - 1][2]
        assert abs(fin["s"] - WORKED[k - 1][1]) < 0.02


def test_one_vote_per_drive_three_crossings():
    passes = [mk("DA", "hit", t=T0 + i * 60_000, seq=i + 1) for i in range(3)]
    res, fin = fold_count(passes, P)
    assert [r["outcome"] for r in res] == ["hit", "neutral", "neutral"]
    assert [r["votes"] for r in res] == [True, False, False]
    assert fin["n_hit"] == 1 and fin["n_neutral"] == 2 and 0.99 < fin["s"] <= 1.0
    assert fin["state"] == "unconfirmed"


def test_slow_and_poor_gps_passes_are_neutral():
    slow = mk("DA", "clean", speed=11.9 / 3.6)
    bad_gps = mk("DB", "clean", acc=15.1)
    no_speed = mk("DC", "clean", speed=None)
    res, fin = fold_count([mk("D0", "hit"), slow, bad_gps, no_speed], P)
    assert [r["outcome"] for r in res] == ["hit", "neutral", "neutral", "neutral"]
    assert fin["s"] == 1.0
    ok = mk("DD", "clean", speed=12.0 / 3.6, acc=15.0)
    res, _ = fold_count([ok], P)
    assert res[0]["outcome"] == "clean"


def test_decay_first_and_negative_never_decays():
    H = P["trust"]["half_life_d"]
    assert math.isclose(decay(4.0, H * DAY_MS, H), 2.0)
    assert decay(-1.0, 1000 * DAY_MS, H) == -1.0 and decay(0.0, DAY_MS, H) == 0.0
    passes = [mk("D1", "hit"), mk("D2", "hit", t=T0 + H * DAY_MS)]
    res, fin = fold_count(passes, P)
    assert math.isclose(res[1]["s_before"], 0.5) and math.isclose(fin["s"], 1.5)


def test_read_time_decay_equals_fold_decay():
    H = P["trust"]["half_life_d"]
    passes = [mk(f"D{i}", "hit") for i in range(4)]
    _, fin = fold_count(passes, P)
    hz = {"s": fin["s"], "t_last": fin["t_last"], "half_life_d": H, "ever_confirmed": True, "n_clean": 0}
    for days in (0, 1, 30, 120, 170, 400):
        now = T0 + int(days * DAY_MS)
        # the fold's decay before a neutral pass at `now` must equal the read-time decay at `now`
        res, _ = fold_count(passes + [mk("DZ", "neutral", t=now, speed=1.0)], P)
        assert math.isclose(read_s(hz, now), res[-1]["s_before"], rel_tol=1e-9)
    # SPEC §10.8: s = 4 reaches the speak edge (1.5) after about 170 days (1.4 half-lives)
    assert read_state(hz, T0 + int(165 * DAY_MS), P)[1] == "confirmed"
    assert read_state(hz, T0 + int(175 * DAY_MS), P)[1] == "fading"


def test_states_and_retire_needs_three_cleans():
    t = P["trust"]
    assert state_of(-2.0, False, 2, t) == "candidate"
    assert state_of(-1.5, False, 3, t) == "retired"
    assert state_of(1.49, True, 0, t) == "fading" and state_of(1.49, False, 0, t) == "unconfirmed"
    assert state_of(0.49, True, 0, t) == "candidate"


def test_finalize_is_derived_and_order_free():
    passes = [mk("D2", "hit", t=T0 + 5), mk("D1", "hit", t=T0), mk("D3", "clean", t=T0 + 9)]
    hz = {"hazard_id": "hz_x", "class": "breaker"}
    h1, p1 = finalize(hz, passes, P)
    h2, p2 = finalize(hz, list(reversed(passes)), P)
    assert h1 == h2 and p1 == p2
    assert [p["outcome"] for p in sorted(p1, key=lambda p: p["t_ms"])] == ["hit", "hit", "clean"]
    assert abs(h1["s"] - 1.0) < 1e-6 and h1["ever_confirmed"] and h1["state"] == "fading"
