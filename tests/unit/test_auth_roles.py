"""Two kinds of login (docs/CONTRACTS.md §14): admin (everything) and user (the polished app; no drives API)."""
import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_drives import drive_id_for, straight_drive  # noqa: E402
from pipeline_helpers import ingest  # noqa: E402
from test_auth_drives import PW, T0, call, env, login  # noqa: E402,F401  (env is a fixture)

from sba.api import auth as A  # noqa: E402


def _bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_both_local_logins_and_roles(env):
    st, out, _ = login(env, "admin123", "admin123")
    assert st == 200 and out["role"] == "admin" and out["user"] == "admin123"
    assert A.token_claims(out["token"])["r"] == "admin"
    st, out, _ = login(env, "user123", "user123")
    assert st == 200 and out["role"] == "user" and out["user"] == "user123"
    assert A.token_claims(out["token"]) == {"u": "user123", "r": "user", "exp": out["expires_at_ms"]}
    for u, p in (("user123", "admin123"), ("admin123", "user123"), ("user123", "")):
        assert login(env, u, p)[0] == 401


def test_login_list_and_old_single_form(env, monkeypatch):
    seen = {}
    monkeypatch.setenv("SBA_LOGIN_PARAM", "/sba/login")
    monkeypatch.setattr(A, "_ssm", lambda name: seen[name])
    # old form: one admin
    seen["/sba/login"] = json.dumps({"username": "boss", "password": "pw1"})
    st, out, _ = login(env, "boss", "pw1")
    assert st == 200 and out["role"] == "admin"
    assert login(env, "user123", "user123")[0] == 401  # no local default once SSM is set
    # new form: a list with roles
    seen["/sba/login"] = json.dumps({"users": [{"username": "boss", "password": "pw1", "role": "admin"},
                                               {"username": "user123", "password": "user123", "role": "user"}]})
    assert login(env, "boss", "pw1")[1]["role"] == "admin"
    assert login(env, "user123", "user123")[1]["role"] == "user"
    assert login(env, "boss", "user123")[0] == 401
    # a bad value is "not configured", never a 500 or a guess
    for bad in ("not json", "[]", json.dumps({"users": []}),
                json.dumps({"users": [{"username": "a", "password": "b", "role": "root"}]}),
                json.dumps({"users": [{"username": "", "password": "b", "role": "user"}]})):
        seen["/sba/login"] = bad
        st, out, _ = login(env, "a", "b")
        assert st == 503 and out["error"]["code"] == "auth_not_configured", bad


def test_env_accounts_list(env, monkeypatch):
    monkeypatch.setenv("SBA_LOGIN_USERS", json.dumps({"users": [{"username": "x", "password": "y", "role": "user"}]}))
    assert login(env, "x", "y")[1]["role"] == "user"
    assert login(env, "admin123", "admin123")[0] == 401


def test_old_token_without_role_is_admin(env):
    seg = A._b64e(json.dumps({"u": "admin123", "exp": T0 + 10**12}, separators=(",", ":")).encode())
    old = f"{seg}.{A._sign(seg)}"
    assert A.token_claims(old, now_ms=T0)["r"] == "admin"
    assert call(env, "GET", "/v1/drives", headers=_bearer(old))[0] == 200
    # a signed token with an unknown role is not valid (never upgraded to admin)
    seg = A._b64e(json.dumps({"u": "x", "exp": T0 + 10**12, "r": "root"}).encode())
    assert A.token_claims(f"{seg}.{A._sign(seg)}", now_ms=T0) is None
    with pytest.raises(ValueError):
        A.make_token("x", role="root")


def test_user_gets_403_on_drives_but_can_upload(env):
    d = straight_drive(T0, tag=1)
    ingest(env, *d)
    did = d[0]["drive_id"]
    utok = login(env, "user123", "user123")[1]["token"]
    atok = login(env, "admin123", "admin123")[1]["token"]
    for path in ("/v1/drives", f"/v1/drives/{did}"):
        st, out, _ = call(env, "GET", path, headers=_bearer(utok))
        assert st == 403 and out["error"]["code"] == "admin_only"
        assert call(env, "GET", path, headers=_bearer(atok))[0] == 200
        assert call(env, "GET", path, headers=PW)[0] == 200
    # the user's own Live map drive uploads: PUT, chunk url, blob, complete
    new = drive_id_for(T0, 77)
    h = _bearer(utok)
    assert call(env, "PUT", f"/v1/drives/{new}", {"schema": "sba.drive/1", "drive_id": new}, h)[0] == 201
    st, out, _ = call(env, "POST", f"/v1/drives/{new}/chunks/0/url", {}, h)
    assert st == 200
    blob = gzip.compress(json.dumps({"seq": 0}).encode())
    assert call(env, "PUT", f"/v1/_blob/raw/{new}/chunk-00000.json.gz", blob, h)[0] == 200
    st, out, _ = call(env, "POST", f"/v1/drives/{new}/complete", {"n_chunks": 1}, h)
    assert st == 202, out
    # everything Live map / Warn read stays public
    for path in ("/v1/health", "/v1/config", "/v1/hazards"):
        assert call(env, "GET", path, headers=h)[0] == 200


def test_user_can_ask_for_routes(env):
    """POST /v1/route is for both apps: a user token is accepted (local fake provider), no token is 401."""
    utok = call(env, "POST", "/v1/auth/login", {"username": "user123", "password": "user123"})[1]["token"]
    body = {"from": {"lat": 12.9569, "lon": 77.7011}, "to": {"lat": 12.9582, "lon": 77.6675}}
    assert call(env, "POST", "/v1/route", body, headers=_bearer(utok))[0] == 200
    assert call(env, "POST", "/v1/route", body)[0] == 401
