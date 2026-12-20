import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_metrics import call, env, token  # noqa: E402,F401


def test_alert_needs_login_and_is_stored(env):
    body = json.dumps({"kind": "fall", "t_epoch_ms": 1797000000000, "lat": 12.9569, "lon": 77.7011,
                       "speed_kmh": 31.0, "peak_g": 4.2, "reasons": ["hard_jolt", "still"]}).encode()
    assert call(env, "/v1/alerts", method="POST", body=body)[0] == 401
    st, out = call(env, "/v1/alerts", token(env, "user123"), method="POST", body=body)
    assert st == 201 and out["stored"] is True and out["notified"] == []
    keys = [k for k in env.storage.list("derived/alerts/")] if hasattr(env.storage, "list") else None
    if keys is not None:
        assert len(keys) == 1
        rec = json.loads(env.storage.get_bytes(keys[0]))
        assert rec["lat"] == 12.9569 and rec["user"] == "user123" and rec["kind"] == "fall"


def test_alert_rejects_bad_coords_and_big_bodies(env):
    h = token(env, "user123")
    assert call(env, "/v1/alerts", h, method="POST", body=json.dumps({"lat": 99, "lon": 0}).encode())[0] == 400
    assert call(env, "/v1/alerts", h, method="POST", body=b"{" + b" " * 5000 + b"}")[0] == 413
