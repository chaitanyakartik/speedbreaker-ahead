"""SIMULATED drives for tests and `make prove-sim` only. Never real data; every record says SIMULATED.

`make_drive(spec, seed)` returns (drive.json dict, chunk dicts in docs/CONTRACTS.md §1 format, ground truth).

Model (deliberately simple; the knobs are in DEFAULT_SPEC, each with its physical reading):
- Route: turtle geometry from an origin near Bengaluru: ("straight", m) and ("turn", deg, radius_m) pieces, so heading,
  yaw rate (v * curvature) and lateral acceleration (v^2 * curvature) are consistent. "rev" drives it backwards, so the
  same physical humps are crossed in the other direction.
- Speed: piecewise-linear knots over driven distance (braking and acceleration episodes come from the knots), with an
  optional stationary hold at the start.
- Road: half-sine humps across both wheel tracks; short single-track hits (potholes, manholes) as "other". The profile is
  smoothed over the tyre contact patch. Front axle at x, rear axle at x - wheelbase.
- Body: base-excited second-order heave (f_n, damping) driven by a front-weighted mix of the axle inputs, plus a small
  direct share through a wheel-hop resonance (the high-frequency part), plus a braking dive transient.
- Noise: road roughness (scaled with speed), engine vibration (a drifting sinusoid), sensor white noise.
- Phone: rigid mount with a tilted orientation, so gravity sits on device y and z, not only z. IMU timestamps jitter
  around the nominal rate, with optional gaps. GPS at 1 Hz with time-correlated position error, speed sometimes null.
- Truth time: the front axle reaching the feature's leading edge (SPEC §13.2 labelling rule). The phone/GPS position is
  taken at the front axle (a simplification).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math

import numpy as np
from scipy import signal

G = 9.80665
R_EARTH_M = 6371008.8
SIM_HZ = 400.0
CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
SIM_LABEL = "SIMULATED"

DEFAULT_SPEC: dict = {
    "origin": [12.9716, 77.5946],  # near Bengaluru
    "heading0_deg": 80.0,
    "route": [["straight", 400.0]],
    "direction": "fwd",  # fwd | rev
    "speed_kmh": 25.0,
    "speed_knots": None,  # [[driven_m, kmh], ...] overrides speed_kmh
    "hold_start_s": 4.0,  # stationary before moving off
    "humps": [],  # [{"at_m": route chainage of the centre, "chord_m": 3.5, "rise_m": 0.08}]
    "others": [],  # [{"at_m", "len_m": 0.5, "height_m": -0.04, "track": "left"|"right"}]  potholes/manholes
    "wheelbase_m": 2.45,
    "body": {"fn_hz": 1.3, "zeta": 0.3, "front_weight": 0.6, "direct": 0.1, "wheelhop_hz": 12.0,
             "dive_m_per_mps2": 0.004},
    "noise": {"road_mps2_at_30kmh": 0.2, "engine_mps2": 0.08, "sensor_mps2": 0.02, "gyro_dps": 0.3},
    "imu_hz": 60.0,
    "jitter_frac": 0.15,
    "gaps": [],  # [[t_s since start of recording, dur_ms]]
    "interval_unit": "ms",  # what the browser reports in interval_ms: "ms" or "s" (the detector must ignore it)
    "mount": {"tilt_deg": 25.0, "roll_deg": 4.0, "yaw_deg": 2.0},
    "remount_at_s": None,  # rotate the phone by remount_deg at this time (mount_moved test)
    "remount_deg": 20.0,
    "gyro": True,
    "linear": True,
    "gps_noise_m": 3.0,
    "gps_tau_s": 20.0,
    "speed_null_frac": 0.0,
    "clock_drift_ppm": 0.0,
    "start_epoch_ms": None,  # default: derived from the seed
    "vehicle_class": "car",
    "chunk_ms": 60000.0,
}


# ---------------------------------------------------------------- helpers
def ulid_from(t_ms: int, key: bytes) -> str:
    """ULID-shaped id: 48-bit time + 80 bits from sha256(key). 26 Crockford base32 chars, first char 0-7."""
    rnd = int.from_bytes(hashlib.sha256(key).digest()[:10], "big")
    n = ((int(t_ms) & ((1 << 48) - 1)) << 80) | rnd
    out = []
    for _ in range(26):
        out.append(CROCKFORD[n & 31])
        n >>= 5
    return "".join(reversed(out))


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _rot(axis: str, deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    if axis == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def mount_matrix(tilt_deg: float, roll_deg: float, yaw_deg: float) -> np.ndarray:
    """Vehicle frame (x fwd, y left, z up) -> device frame. Base: phone upright on the windscreen facing the driver
    (device x = right, y = up, z = towards the driver), then leaned back by tilt and rolled/yawed slightly."""
    r0 = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, 1.0], [-1.0, 0.0, 0.0]])
    return _rot("z", roll_deg) @ _rot("x", -tilt_deg) @ _rot("y", yaw_deg) @ r0


# ---------------------------------------------------------------- route
def build_route(spec: dict, ds: float = 0.1) -> dict:
    """Arrays over route chainage: s, east, north, heading_deg, curvature (1/m, + = left turn)."""
    s_list, k_list = [0.0], []
    for piece in spec["route"]:
        if piece[0] == "straight":
            n = max(1, int(round(piece[1] / ds)))
            k_list += [0.0] * n
        elif piece[0] == "turn":
            ang, radius = float(piece[1]), float(piece[2])
            length = abs(math.radians(ang)) * radius
            n = max(1, int(round(length / ds)))
            k_list += [math.copysign(1.0 / radius, ang)] * n  # + = left (counter-clockwise)
        else:
            raise ValueError(f"unknown route piece {piece!r}")
    k = np.array(k_list)
    n = len(k)
    s = np.arange(n + 1) * ds
    psi0 = math.radians(90.0 - spec["heading0_deg"])  # math angle from east
    psi = psi0 + np.concatenate([[0.0], np.cumsum(k * ds)])
    east = np.concatenate([[0.0], np.cumsum(np.cos(psi[:-1]) * ds)])
    north = np.concatenate([[0.0], np.cumsum(np.sin(psi[:-1]) * ds)])
    heading = (90.0 - np.degrees(psi)) % 360.0
    curv = np.concatenate([k, [0.0]])
    return {"s": s, "east": east, "north": north, "heading": heading, "curv": curv, "length": float(s[-1])}


def _driven(route: dict, direction: str) -> dict:
    """Route arrays re-indexed by driven distance x for this direction."""
    if direction == "fwd":
        return dict(route)
    return {"s": route["s"], "east": route["east"][::-1].copy(), "north": route["north"][::-1].copy(),
            "heading": (route["heading"][::-1] + 180.0) % 360.0, "curv": -route["curv"][::-1].copy(),
            "length": route["length"]}


def enu_to_ll(lat0: float, lon0: float, e, n):
    k = math.pi / 180.0 * R_EARTH_M
    return lat0 + np.asarray(n) / k, lon0 + np.asarray(e) / (k * math.cos(math.radians(lat0)))


# ---------------------------------------------------------------- kinematics
def _speed_profile(spec: dict, length: float):
    knots = spec.get("speed_knots")
    if knots:
        xs = np.array([float(a) for a, _ in knots])
        vs = np.array([float(b) for _, b in knots]) / 3.6
    else:
        xs, vs = np.array([0.0, length]), np.array([spec["speed_kmh"], spec["speed_kmh"]]) / 3.6
    if np.any(vs <= 0.3):
        raise ValueError("speed knots must stay above ~1 km/h (use hold_start_s for a stop)")
    return xs, vs


def _kinematics(spec: dict, length: float):
    """x(t), v(t), a(t) on the SIM_HZ grid. Starts stationary for hold_start_s, then accelerates gently to the first
    knot speed over a short distance taken from the start of the route."""
    xs, vs = _speed_profile(spec, length)
    dx = 0.02
    x = np.arange(0.0, length + dx, dx)
    v = np.interp(x, xs, vs)
    # pull-away: ramp up from 1 m/s at x=0 at 1.5 m/s^2 until it meets the profile
    v_pull = np.sqrt(1.0 + 2 * 1.5 * x)
    v = np.minimum(v, v_pull)
    t_of_x = np.concatenate([[0.0], np.cumsum(dx / (0.5 * (v[1:] + v[:-1])))])
    hold = float(spec.get("hold_start_s") or 0.0)
    t_end = hold + t_of_x[-1]
    t = np.arange(0.0, t_end, 1.0 / SIM_HZ)
    xt = np.where(t < hold, 0.0, np.interp(t - hold, t_of_x, x))
    vt = np.where(t < hold, 0.0, np.interp(xt, x, v))
    at = np.gradient(vt, 1.0 / SIM_HZ)
    at = _smooth(at, int(0.3 * SIM_HZ))
    return t, xt, vt, at


def _smooth(a: np.ndarray, n: int) -> np.ndarray:
    if n <= 1:
        return a
    k = np.ones(n) / n
    return np.convolve(a, k, mode="same")


# ---------------------------------------------------------------- road and body
def _features(spec: dict, length: float) -> list[dict]:
    """Every road feature in driven-distance coordinates: x0 (leading edge), length, height, tracks, class."""
    out = []
    rev = spec["direction"] == "rev"
    for h in spec["humps"]:
        L = float(h.get("chord_m", 3.5))
        c = float(h["at_m"])
        c = length - c if rev else c
        out.append({"x0": c - L / 2, "len": L, "h": float(h.get("rise_m", 0.08)), "tracks": ("left", "right"),
                    "class": "breaker"})
    for o in spec["others"]:
        L = float(o.get("len_m", 0.5))
        c = float(o["at_m"])
        c = length - c if rev else c
        tr = o.get("track", "left")
        if rev:  # driving the other way puts the feature under the other wheel track
            tr = {"left": "right", "right": "left"}.get(tr, tr)
        out.append({"x0": c - L / 2, "len": L, "h": float(o.get("height_m", -0.04)), "tracks": (tr,),
                    "class": "other"})
    return out


def _profile(xq: np.ndarray, feats: list[dict], track: str) -> np.ndarray:
    z = np.zeros_like(xq)
    for f in feats:
        if track not in f["tracks"]:
            continue
        u = (xq - f["x0"]) / f["len"]
        m = (u >= 0) & (u <= 1)
        z[m] += f["h"] * np.sin(np.pi * u[m])
    return z


def _axle_input(x: np.ndarray, feats: list[dict], patch_m: float = 0.15) -> np.ndarray:
    """Mean of the two wheel tracks at axle position x(t), smoothed over the tyre contact patch."""
    offs = np.linspace(-patch_m / 2, patch_m / 2, 7)
    z = np.zeros_like(x)
    for o in offs:
        z += 0.5 * (_profile(x + o, feats, "left") + _profile(x + o, feats, "right"))
    return z / len(offs)


def _second_order_lsim(u: np.ndarray, fn: float, zeta: float, num_kind: str) -> np.ndarray:
    wn = 2 * math.pi * fn
    den = [1.0, 2 * zeta * wn, wn * wn]
    num = [2 * zeta * wn, wn * wn] if num_kind == "base" else [wn * wn]
    sysd = signal.cont2discrete((num, den), 1.0 / SIM_HZ, method="bilinear")
    b, a = np.squeeze(sysd[0]), sysd[1]
    return signal.lfilter(b, a, u)


def _body_vertical(spec: dict, t, x, v, a_long, feats) -> tuple[np.ndarray, np.ndarray]:
    body = spec["body"]
    wb = float(spec["wheelbase_m"])
    zf = _axle_input(x, feats)
    zr = _axle_input(x - wb, feats)
    wf = float(body["front_weight"])
    u = wf * zf + (1 - wf) * zr
    # braking dive at the phone: the body settles by dive_m_per_mps2 per m/s^2 of deceleration
    u_dive = -float(body["dive_m_per_mps2"]) * np.maximum(-a_long, 0.0) + 0.5 * float(body["dive_m_per_mps2"]) * \
        np.maximum(a_long, 0.0)
    z_body = _second_order_lsim(u + u_dive, body["fn_hz"], body["zeta"], "base")
    dt = 1.0 / SIM_HZ
    acc_body = np.gradient(np.gradient(z_body, dt), dt)
    # direct share through the wheel-hop resonance (unsprung mass): the high-frequency part
    acc_in = np.gradient(np.gradient(u, dt), dt)
    acc_direct = float(body["direct"]) * _second_order_lsim(acc_in, body["wheelhop_hz"], 0.3, "low")
    pitch = (zf - zr) / wb  # rad, positive = nose up
    pitch_rate_dps = np.degrees(np.gradient(pitch, dt))
    return acc_body + acc_direct, pitch_rate_dps


def _bandnoise(rng, n: int, lo: float, hi: float) -> np.ndarray:
    w = rng.standard_normal(n)
    sos = signal.butter(2, [lo, hi], btype="band", fs=SIM_HZ, output="sos")
    y = signal.sosfilt(sos, w)
    return y / (np.std(y) + 1e-12)


# ---------------------------------------------------------------- main entry
def make_drive(spec: dict, seed: int) -> tuple[dict, list[dict], list[dict]]:
    """One SIMULATED drive. Returns (drive.json dict, chunk dicts (CONTRACTS §1), ground truth list).

    Ground truth: [{"t_ms", "lat", "lon", "class": "breaker"|"other", "heading_deg", "speed_kmh", "provenance"}],
    t_ms = epoch ms when the front axle reaches the feature's leading edge.
    """
    sp = _merge(DEFAULT_SPEC, spec)
    rng = np.random.default_rng(seed)
    spec_key = json.dumps(sp, sort_keys=True, default=str).encode()
    start_epoch = int(sp["start_epoch_ms"] or (1797530000000 + (seed % 100000) * 3_600_000))
    drive_id = ulid_from(start_epoch, b"sba-sim:" + str(seed).encode() + b":" + spec_key)

    route = build_route(sp)
    path = _driven(route, sp["direction"])
    length = path["length"]
    t, x, v, a_long = _kinematics(sp, length)
    n = len(t)
    feats = _features(sp, length)

    xi = np.clip(x, 0, length)
    east = np.interp(xi, path["s"], path["east"])
    north = np.interp(xi, path["s"], path["north"])
    hd = np.interp(xi, path["s"], np.unwrap(np.radians(path["heading"])))
    heading = np.degrees(hd) % 360.0
    curv = np.interp(xi, path["s"], path["curv"])
    yaw_dps = np.degrees(v * curv)  # + = left turn (counter-clockwise about up)
    a_lat = v * v * curv  # + = towards the left

    a_vert, pitch_dps = _body_vertical(sp, t, x, v, a_long, feats)
    nz = sp["noise"]
    vscale = np.maximum(v / (30 / 3.6), 0.05)
    road = nz["road_mps2_at_30kmh"] * vscale
    a_vert = a_vert + road * _bandnoise(rng, n, 1.0, 20.0)
    a_lat_n = a_lat + 0.4 * road * _bandnoise(rng, n, 0.5, 15.0)
    a_long_n = a_long + 0.3 * road * _bandnoise(rng, n, 0.5, 15.0)
    f_v = np.stack([a_long_n, a_lat_n, G + a_vert], axis=1)  # specific force, vehicle frame
    roll_dps = 0.5 * road * _bandnoise(rng, n, 0.5, 5.0)
    w_v = np.stack([roll_dps, pitch_dps, yaw_dps], axis=1)  # deg/s about x, y, z

    m = sp["mount"]
    R1 = mount_matrix(m["tilt_deg"], m["roll_deg"], m["yaw_deg"])
    R = np.broadcast_to(R1, (n, 3, 3)).copy()
    if sp.get("remount_at_s") is not None:
        R2 = _rot("x", float(sp["remount_deg"])) @ R1
        R[t >= float(sp["remount_at_s"])] = R2
    f_d = np.einsum("nij,nj->ni", R, f_v)
    g_d = np.einsum("nij,j->ni", R, np.array([0.0, 0.0, G]))
    w_d = np.einsum("nij,nj->ni", R, w_v)
    # engine vibration: present once the engine runs (whole drive), frequency drifts with speed
    f_eng = 25.0 + 0.6 * v
    phase = 2 * np.pi * np.cumsum(f_eng) / SIM_HZ
    eng = nz["engine_mps2"] * np.stack([np.sin(phase + k) for k in (0.0, 1.3, 2.6)], axis=1)
    f_d = f_d + eng + nz["sensor_mps2"] * rng.standard_normal((n, 3))
    w_d = w_d + nz["gyro_dps"] * rng.standard_normal((n, 3))

    # ---- IMU timestamps (jittered), gaps
    hz = float(sp["imu_hz"])
    nominal = 1000.0 / hz
    n_imu = int(t[-1] * hz * 1.2) + 10
    steps = nominal * (1.0 + np.clip(sp["jitter_frac"] * rng.standard_normal(n_imu), -0.6, 0.6))
    ts = np.cumsum(steps) / 1000.0
    ts = ts[ts < t[-1]]
    keep = np.ones(len(ts), bool)
    for g0, dur in sp["gaps"]:
        keep &= ~((ts >= g0) & (ts < g0 + dur / 1000.0))
    ts = ts[keep]
    mono0 = 1234.5 + float(seed % 1000)
    t_mono = mono0 + ts * 1000.0

    def at(col):
        return np.interp(ts, t, col)

    ax, ay, az = at(f_d[:, 0]), at(f_d[:, 1]), at(f_d[:, 2])
    lin = [at(f_d[:, k] - g_d[:, k]) for k in range(3)]
    gx, gy, gz = at(w_d[:, 0]), at(w_d[:, 1]), at(w_d[:, 2])  # device x, y, z rates; stored gx=beta(x) gy=gamma(y)
    iv = np.diff(np.concatenate([[t_mono[0] - nominal], t_mono]))
    interval = iv / 1000.0 if sp["interval_unit"] == "s" else iv

    drift = float(sp["clock_drift_ppm"]) * 1e-6

    def epoch_of(ts_s):
        return start_epoch + np.asarray(ts_s) * 1000.0 * (1.0 + drift)

    # ---- GPS at 1 Hz, time-correlated error
    lat0, lon0 = sp["origin"]
    fix_t = np.arange(1.0, t[-1], 1.0)
    nf = len(fix_t)
    sig = float(sp["gps_noise_m"]) / math.sqrt(2)
    alpha = math.exp(-1.0 / float(sp["gps_tau_s"]))
    err = np.zeros((nf, 2))
    if nf:
        err[0] = rng.standard_normal(2) * sig
    for i in range(1, nf):
        err[i] = alpha * err[i - 1] + math.sqrt(1 - alpha * alpha) * sig * rng.standard_normal(2)
    err += 0.1 * sig * rng.standard_normal((nf, 2))
    fe = np.interp(fix_t, t, east) + err[:, 0]
    fn = np.interp(fix_t, t, north) + err[:, 1]
    flat, flon = enu_to_ll(lat0, lon0, fe, fn)
    fv = np.interp(fix_t, t, v)
    fh = np.degrees(np.interp(fix_t, t, hd)) % 360.0
    speeds, heads = [], []
    for i in range(nf):
        if rng.random() < sp["speed_null_frac"]:
            speeds.append(None)
            heads.append(None)
            continue
        s_ = float(max(fv[i] + 0.15 * rng.standard_normal(), 0.0)) if fv[i] > 0.05 else 0.0
        speeds.append(round(s_, 2))
        heads.append(round(float(fh[i]), 1) if fv[i] >= 1.0 else None)
    acc = np.round(np.maximum(3.0, 1.5 * float(sp["gps_noise_m"]) + 0.5 * np.abs(rng.standard_normal(nf))), 1)
    f_epoch = np.round(epoch_of(fix_t)).astype(np.int64)
    f_recv = mono0 + fix_t * 1000.0 + 150.0 + 200.0 * rng.random(nf)

    # ---- chunks
    chunk_ms = float(sp["chunk_ms"])
    t_end_mono = mono0 + t[-1] * 1000.0
    n_chunks = max(1, int(math.ceil((t_end_mono - mono0) / chunk_ms)))
    chunks = []
    for k in range(n_chunks):
        c0, c1 = mono0 + k * chunk_ms, mono0 + (k + 1) * chunk_ms
        mi = (t_mono >= c0) & (t_mono < c1)
        mg = (f_recv >= c0) & (f_recv < c1)

        def r(a, d=4, mask=mi):
            return [round(float(q), d) for q in a[mask]]

        imu = {"t_mono_ms": r(t_mono, 3), "ax": r(ax), "ay": r(ay), "az": r(az),
               "lax": r(lin[0]) if sp["linear"] else None, "lay": r(lin[1]) if sp["linear"] else None,
               "laz": r(lin[2]) if sp["linear"] else None,
               "gx": r(gx, 3) if sp["gyro"] else None, "gy": r(gy, 3) if sp["gyro"] else None,
               "gz": r(gz, 3) if sp["gyro"] else None, "interval_ms": r(interval, 5)}
        gi = np.nonzero(mg)[0]
        gps = {"t_epoch_ms": [int(f_epoch[i]) for i in gi], "t_recv_mono_ms": [round(float(f_recv[i]), 3) for i in gi],
               "lat": [round(float(flat[i]), 7) for i in gi], "lon": [round(float(flon[i]), 7) for i in gi],
               "acc_m": [float(acc[i]) for i in gi], "speed_mps": [speeds[i] for i in gi],
               "heading_deg": [heads[i] for i in gi]}
        chunks.append({"schema": "sba.chunk/1", "drive_id": drive_id, "seq": k, "t0_mono_ms": round(c0, 3),
                       "t1_mono_ms": round(c1, 3), "provenance": SIM_LABEL, "simulated": True, "imu": imu, "gps": gps})

    clock_pairs = [[int(round(float(epoch_of(s)))), round(mono0 + s * 1000.0, 3)]
                   for s in np.arange(0.0, t[-1], 10.0)]
    measured = float(1000.0 / np.median(np.diff(t_mono))) if len(t_mono) > 1 else 0.0
    vclass = sp["vehicle_class"]
    drive = {
        "schema": "sba.drive/1", "drive_id": drive_id, "device_id": "d_sim" + drive_id[-8:].lower(),
        "source": "synthetic", "provenance": SIM_LABEL, "simulated": True,
        "platform": "synthetic", "app_version": "sim", "accel_sign": 1,
        "vehicle": {"class": vclass, "wheelbase_m": float(sp["wheelbase_m"]), "label": "SIMULATED " + vclass},
        "mount": "rigid", "started_at": int(start_epoch), "ended_at": int(round(float(epoch_of(t[-1])))),
        "imu_rate_hz_measured": round(measured, 2), "imu_interval_ms_median": round(float(np.median(iv)), 3),
        "clock_pairs": clock_pairs, "n_chunks": n_chunks, "markers": [], "privacy_trim_m": 0,
        "start_on_route": True, "passenger_labels": [], "client_log": [], "status": "uploaded",
        "sim": {"seed": int(seed), "direction": sp["direction"], "note": "SIMULATED — synthetic drive, not a real recording"},
    }

    truth = []
    for f in feats:
        if f["x0"] <= 0 or f["x0"] >= length:
            continue
        i = int(np.searchsorted(x, f["x0"]))
        if i >= n:
            continue
        ts_hit = t[i]
        la, lo = enu_to_ll(lat0, lon0, east[i], north[i])
        truth.append({"t_ms": int(round(float(epoch_of(ts_hit)))), "lat": float(la), "lon": float(lo),
                      "class": f["class"], "heading_deg": round(float(heading[i]), 1),
                      "speed_kmh": round(float(v[i] * 3.6), 2), "provenance": SIM_LABEL})
    truth.sort(key=lambda r: r["t_ms"])
    return drive, chunks, truth
