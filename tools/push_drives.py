"""`make push-drives [ONLY=<drive_id>]` (AWS-MIGRATION §6, STACK-LOCAL §9.3): re-upload the laptop's drives through
the deployed API exactly as the phone does, so every drive is genuinely ingested and processed by AWS.

Per drive, one at a time in `started_at` order: `PUT /v1/drives/{id}` -> for each chunk `POST …/chunks/{seq}/url` and
`PUT <url>` with the bytes (an S3 presigned URL gets only its own headers, never the passcode) -> `POST …/complete`
-> poll `GET /v1/runs/{run_id}` until the execution ends. The next drive starts only after it SUCCEEDED (a 409
`run_in_progress` is waited out). A drive already `done` on AWS is skipped (re-running is safe); a drive whose last run
failed is retried with `attempt + 1` only with `--retry-failed`. Simulated drives are skipped unless
`--include-simulated`.

THE OWNER RUNS THIS:  AWS_PROFILE=winterhacks AWS_REGION=ap-south-1 SBA_PUSH_PASSCODE=… uv run python tools/push_drives.py
The API base comes from `--api-base` or SBA_API_BASE_URL (.env.aws: https://<cloudfront>/v1); the passcode from
SBA_PUSH_PASSCODE (else SBA_WRITE_PASSCODE). It is never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aws_guard  # noqa: E402

TERMINAL = ("SUCCEEDED", "FAILED", "TIMED_OUT", "ABORTED")
CHUNK_CT = "application/gzip"


class PushError(Exception):
    pass


class Http:
    """The tiny HTTP layer (urllib). Tests replace it with one over the local app or the Lambda shim."""

    def request(self, method: str, url: str, headers: dict, body: bytes | None = None) -> tuple[int, bytes]:
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - the owner's https API / S3 URL
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()


def local_drives(storage, only: str | None = None, include_simulated: bool = False) -> tuple[list[dict], list]:
    """(drives to push in started_at order, [(drive_id, reason)] skipped) from the local raw files."""
    drives, skipped = [], []
    for key in storage.list("raw/"):
        if not key.endswith("/drive.json") or key.count("/") != 2:
            continue
        rec = json.loads(storage.get_bytes(key))
        did = key.split("/")[1]
        if only and did != only:
            continue
        if rec.get("simulated") is True and not include_simulated:
            skipped.append((did, "simulated"))
            continue
        chunks = storage.list(f"raw/{did}/chunk-")
        want = [f"raw/{did}/chunk-{i:05d}.json.gz" for i in range(len(chunks))]
        if not chunks or chunks != want:
            skipped.append((did, f"chunks not contiguous from 0 ({len(chunks)} found)"))
            continue
        if rec.get("n_chunks") not in (None, len(chunks)):
            skipped.append((did, f"drive.json says n_chunks={rec['n_chunks']}, found {len(chunks)}"))
            continue
        drives.append({"drive_id": did, "record": rec, "chunks": chunks,
                       "started_at": rec.get("started_at") or 0})
    if only and not drives and not skipped:
        skipped.append((only, "no raw/<id>/drive.json on the laptop"))
    drives.sort(key=lambda d: (d["started_at"], d["drive_id"]))
    return drives, skipped


class Pusher:
    def __init__(self, api_base: str, passcode: str, http: Http | None = None, poll_s: float = 5.0,
                 timeout_s: float = 1800.0, retry_failed: bool = False, log=print):
        self.base = api_base.rstrip("/")
        u = urllib.parse.urlsplit(self.base)
        self.origin = f"{u.scheme}://{u.netloc}"
        self.passcode = passcode
        self.http = http or Http()
        self.poll_s, self.timeout_s, self.retry_failed, self.log = poll_s, timeout_s, retry_failed, log

    # -- http helpers --
    def _api(self, method: str, path: str, body=None) -> tuple[int, dict]:
        headers = {"x-sba-passcode": self.passcode}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        st, raw = self.http.request(method, self.base + path, headers, data)
        try:
            out = json.loads(raw or b"{}")
        except ValueError:
            out = {"raw": raw[:200].decode("utf-8", "replace")}
        return st, out

    def _put_chunk(self, url_info: dict, data: bytes) -> None:
        url = url_info["url"]
        headers = dict(url_info.get("headers") or {})
        if url.startswith("/"):  # the local blob route: same origin, needs the passcode
            url = self.origin + url
            headers["x-sba-passcode"] = self.passcode
        elif not url.startswith("https://"):
            raise PushError(f"refusing a non-https upload URL: {url.split('?')[0]}")
        st, raw = self.http.request("PUT", url, headers, data)
        if st not in (200, 201, 204):
            raise PushError(f"chunk PUT -> HTTP {st}: {raw[:200]!r}")

    # -- one drive --
    def push(self, d: dict, storage) -> dict:
        did = d["drive_id"]
        st, cur = self._api("GET", f"/drives/{did}")
        attempt = 1
        if st == 200:
            if cur.get("status") == "done":
                self.log(f"{did}: already done on AWS (run {cur.get('run_id')}), skipped")
                return {"drive_id": did, "status": "skipped", "run_id": cur.get("run_id")}
            rid = cur.get("run_id") or ""
            prev = int(rid.rsplit("-a", 1)[1]) if "-a" in rid and rid.rsplit("-a", 1)[1].isdigit() else 0
            if cur.get("status") == "failed":
                if not self.retry_failed:
                    raise PushError(f"{did}: its last run {rid} failed ({cur.get('error')}); "
                                    f"rerun with --retry-failed to start attempt {prev + 1}")
                attempt = prev + 1
            elif prev:
                attempt = prev  # processing / uploaded: the same attempt is idempotent
        elif st != 404:
            raise PushError(f"{did}: GET drive -> HTTP {st} {cur}")
        rec = {k: v for k, v in d["record"].items() if k not in ("status", "run_id", "summary", "quality", "error")}
        st, out = self._api("PUT", f"/drives/{did}", rec)
        if st not in (200, 201):
            raise PushError(f"{did}: PUT drive -> HTTP {st} {out}")
        for seq, key in enumerate(d["chunks"]):
            data = storage.get_bytes(key)
            st, info = self._api("POST", f"/drives/{did}/chunks/{seq}/url", {"content_type": CHUNK_CT,
                                                                             "bytes": len(data)})
            if st != 200:
                raise PushError(f"{did}: chunk {seq} url -> HTTP {st} {info}")
            self._put_chunk(info, data)
        self.log(f"{did}: {len(d['chunks'])} chunk(s) uploaded")
        run_id = self._complete(did, len(d["chunks"]), d["record"].get("ended_at"), attempt)
        run = self._wait(run_id)
        if run.get("status") == "DEFERRED":
            self.log(f"{did}: run {run_id} is DEFERRED (SBA_WORKFLOW=deferred): run `make process DRIVE={did}`")
            return {"drive_id": did, "status": "deferred", "run_id": run_id}
        if run.get("status") != "SUCCEEDED":
            raise PushError(f"{did}: run {run_id} ended {run.get('status')}: {run.get('error')}")
        steps = ", ".join(f"{s['name']} {s.get('ms')} ms" for s in run.get("steps") or [])
        self.log(f"{did}: run {run_id} SUCCEEDED ({steps})")
        return {"drive_id": did, "status": "done", "run_id": run_id}

    def _complete(self, did: str, n: int, ended_at, attempt: int) -> str:
        t_end = time.monotonic() + self.timeout_s
        body = {"n_chunks": n, "attempt": attempt}
        if ended_at is not None:
            body["ended_at"] = ended_at
        while True:
            st, out = self._api("POST", f"/drives/{did}/complete", body)
            if st == 202:
                self.log(f"{did}: complete -> run {out['run_id']} ({out.get('workflow')})")
                return out["run_id"]
            err = (out.get("error") or {}) if isinstance(out, dict) else {}
            if st == 409 and err.get("code") == "run_in_progress" and time.monotonic() < t_end:
                self.log(f"{did}: waiting, run {err.get('run_id')} is still RUNNING")
                if err.get("run_id"):
                    self._api("GET", f"/runs/{err['run_id']}")  # lets the API reconcile a finished run
                time.sleep(self.poll_s)
                continue
            raise PushError(f"{did}: complete -> HTTP {st} {out}")

    def _wait(self, run_id: str) -> dict:
        t_end = time.monotonic() + self.timeout_s
        while True:
            st, run = self._api("GET", f"/runs/{run_id}")
            if st == 200 and (run.get("status") in TERMINAL or run.get("status") == "DEFERRED"):
                return run
            if st not in (200, 404) or time.monotonic() > t_end:
                raise PushError(f"run {run_id}: HTTP {st} {run.get('status') if isinstance(run, dict) else ''}"
                                f" after {self.timeout_s:.0f} s")
            time.sleep(self.poll_s)


def main(argv=None, http: Http | None = None, storage=None) -> int:
    ap = argparse.ArgumentParser(description="push the laptop's drives through the deployed API, in order")
    ap.add_argument("--only", help="push just this drive id")
    ap.add_argument("--api-base", help="default: $SBA_API_BASE_URL from .env.aws (https://<cloudfront>/v1)")
    ap.add_argument("--data-dir", help="the laptop's SBA_DATA_DIR holding raw/<id>/ (default: from .env)")
    ap.add_argument("--include-simulated", action="store_true")
    ap.add_argument("--retry-failed", action="store_true")
    ap.add_argument("--poll-s", type=float, default=5.0)
    ap.add_argument("--timeout-s", type=float, default=1800.0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    aws_guard.require_profile("push_drives")
    aws_guard.load_env_aws()
    if storage is None:
        from sba.adapters.local.fs_storage import FsStorage
        from sba.config import data_dir

        storage = FsStorage(Path(a.data_dir) if a.data_dir else data_dir())
    drives, skipped = local_drives(storage, a.only, a.include_simulated)
    for did, why in skipped:
        print(f"{did}: skipped ({why})")
    api = a.api_base or os.environ.get("SBA_API_BASE_URL", "")
    if a.dry_run:
        for d in drives:
            print(f"would push {d['drive_id']} started_at={d['started_at']} chunks={len(d['chunks'])} "
                  f"to {api or '<no api base>'}, then wait for its run")
        return 0
    if not api.startswith("https://") and not os.environ.get("SBA_PUSH_ALLOW_HTTP"):
        print("refusing: the API base must be https://… (set --api-base or SBA_API_BASE_URL in .env.aws)",
              file=sys.stderr)
        return 2
    passcode = os.environ.get("SBA_PUSH_PASSCODE") or os.environ.get("SBA_WRITE_PASSCODE", "")
    if not passcode:
        print("refusing: set SBA_PUSH_PASSCODE to the passcode stored in SSM /sba/write-passcode", file=sys.stderr)
        return 2
    if not drives:
        print("nothing to push")
        return 0 if not a.only else 1
    p = Pusher(api, passcode, http, a.poll_s, a.timeout_s, a.retry_failed)
    for d in drives:
        try:
            p.push(d, storage)
        except PushError as e:
            print(f"STOPPED: {e}", file=sys.stderr)
            return 1
    print(f"pushed {len(drives)} drive(s) in started_at order")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
