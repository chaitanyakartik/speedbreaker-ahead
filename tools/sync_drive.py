"""`make sync DRIVE=<id> VIDEO=<file>`: sync a drive to its dashcam video (SPEC §13.3) and write its sync.json.

    python tools/sync_drive.py DRIVE_ID VIDEO_OR_WAV [--tap-video-s T] [--dry-run]
    python tools/sync_drive.py DRIVE_ID --manual OFFSET_S [--drift-ppm D]

- VIDEO: any file ffmpeg reads (mp4/mov). The audio is extracted with
  `ffmpeg -nostdin -v error -i VIDEO -vn -ac 1 -ar 8000 -f wav <tmp>.wav` (to a temp file, not a pipe: a piped WAV
  has placeholder sizes). Without ffmpeg, pass a pre-extracted .wav instead (`brew install ffmpeg` and run the command
  this tool prints; macOS `afconvert` does not read mp4 video reliably).
- `--tap-video-s T`: optional hint, the video time (s) where you hear the first knuckle taps; the search then runs
  ±5 s around it instead of over the whole audio.
- Accepted → writes sync.json ({offset_s, drift_ppm, method: "xcorr", peak_ratio, …}) and recomputes `t_ms` in an
  existing labels.csv. Refused → writes nothing, exits 1, and says how to sync by hand.
- `--manual OFFSET_S` writes {method: "manual", peak_ratio: null}. Meaning (CONTRACTS §10):
      t_drive_s = offset_s + t_video_s * (1 + drift_ppm * 1e-6),   t_drive_s = s since the drive's first IMU sample.
  So for a manual offset: pause the video on the taps, read its time V, read the drive time D of the tap spike on
  the label page's trace, and use OFFSET_S = D - V (the label page's "align" key does this for you).

Where sync.json goes: `data/drives/<id>/` once the drive is frozen there, else `$SBA_DATA_DIR/labels/<id>/`.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sba.eval import labels as L  # noqa: E402
from sba.eval import sync as S  # noqa: E402


def ffmpeg_cmd(video: str | Path, out_wav: str | Path) -> list[str]:
    return ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-vn",
            # keep the audio on the VIDEO's time axis: pad from t = 0 when the audio stream starts late (review 2)
            "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "8000",
            "-f", "wav", str(out_wav)]


def load_audio(path: str | Path):
    """(samples, rate) from a .wav directly, or from a video through ffmpeg."""
    p = Path(path)
    if not p.is_file():
        raise S.SyncError(f"no such file: {p}")
    if p.suffix.lower() == ".wav":
        return S.read_wav(p)
    if shutil.which("ffmpeg") is None:
        raise S.SyncError(
            "ffmpeg is not installed, so the video's audio cannot be read.\n"
            "  Install it:  brew install ffmpeg   and run this again, or extract the audio yourself:\n"
            f"  {' '.join(ffmpeg_cmd(p, p.with_suffix('.wav')))}\n"
            "  and pass the .wav instead of the video. (macOS afconvert does not read mp4 video reliably.)")
    with tempfile.TemporaryDirectory(prefix="sba-sync-") as td:
        out = Path(td) / "audio.wav"
        r = subprocess.run(ffmpeg_cmd(p, out), capture_output=True, text=True)
        if r.returncode != 0 or not out.is_file():
            raise S.SyncError(f"ffmpeg could not extract audio from {p.name}: {r.stderr.strip()[-400:]}")
        return S.read_wav(out)


def write_and_retime(drive_id: str, sync: dict, tb) -> tuple[Path, int]:
    p = L.write_sync(drive_id, sync)
    return p, L.retime_existing(drive_id, tb)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python tools/sync_drive.py")
    ap.add_argument("drive_id")
    ap.add_argument("video", nargs="?", default=None, help="dashcam video (needs ffmpeg) or a .wav of its audio")
    ap.add_argument("--tap-video-s", type=float, default=None, help="video time of the start taps (optional hint)")
    ap.add_argument("--manual", type=float, default=None, metavar="OFFSET_S", help="write a manual offset instead")
    ap.add_argument("--drift-ppm", type=float, default=0.0, help="with --manual")
    ap.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    a = ap.parse_args(argv)
    from sba.adapters.local.fs_storage import FsStorage
    from sba.config import data_dir

    try:
        drive, chunks, where = L.load_drive_files(a.drive_id, FsStorage(data_dir()))
    except KeyError:
        print(f"sync refused: drive {a.drive_id} is neither imported ($SBA_DATA_DIR/raw-store/raw/{a.drive_id}/) "
              f"nor frozen ({L.fixtures_dir() / a.drive_id}/)", file=sys.stderr)
        return 1
    tb, _imu, _gps = L.drive_timebase(drive, chunks)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if a.manual is not None:
        sync = {"offset_s": a.manual, "drift_ppm": a.drift_ppm, "method": "manual", "peak_ratio": None,
                "mono0_ms": round(tb.mono0_ms, 3), "created_at": now}
        if a.dry_run:
            print(json.dumps(sync))
            return 0
        p, n = write_and_retime(a.drive_id, sync, tb)
        print(f"wrote {p} (manual offset {a.manual:+.3f} s, drift {a.drift_ppm} ppm); labels re-timed: {n}")
        return 0

    if not a.video:
        print("usage: sync_drive.py DRIVE_ID VIDEO_OR_WAV   or   sync_drive.py DRIVE_ID --manual OFFSET_S",
              file=sys.stderr)
        return 2
    try:
        audio, fs = load_audio(a.video)
    except S.SyncError as e:
        print(f"sync refused: {e}", file=sys.stderr)
        return 1
    r = S.sync_from_audio(drive, chunks, audio, fs, tap_video_s=a.tap_video_s)
    print(f"drive {a.drive_id} ({where}); audio {len(audio) / fs:.1f} s at {fs} Hz")
    for n in r.get("notes") or []:
        print(f"  note: {n}")
    if not r["accepted"]:
        print(f"REFUSED: {r['reason']} (peak_ratio {r.get('peak_ratio')}, needs >= {S.RATIO_MIN}).")
        if r.get("offset_s") is not None:
            print(f"  best candidate offset_s {r['offset_s']:+.3f} (NOT written)")
        print("  Try --tap-video-s <video time of the taps>, or sync by hand: in `make label`, pause on the taps and "
              "press `t`, then nudge with [ and ]; or `--manual OFFSET_S`.")
        return 1
    print(f"ACCEPTED: offset_s {r['offset_s']:+.3f}  drift_ppm {r['drift_ppm']}  peak_ratio {r['peak_ratio']}  "
          f"(start taps at video {r['tap_video_s']:.2f} s = drive {r['tap_drive_s']:.2f} s; "
          f"end peak_ratio {r.get('end_peak_ratio')}, measured drift {r.get('drift_measured_ppm')} ppm)")
    sync = {"offset_s": r["offset_s"], "drift_ppm": r["drift_ppm"], "method": "xcorr", "peak_ratio": r["peak_ratio"],
            "end_peak_ratio": r.get("end_peak_ratio"), "drift_measured_ppm": r.get("drift_measured_ppm"),
            "echo_ratio": r.get("echo_ratio"), "tap_video_s": r["tap_video_s"], "tap_drive_s": r["tap_drive_s"],
            "mono0_ms": r["mono0_ms"], "video": Path(a.video).name, "created_at": now}
    if a.dry_run:
        print(json.dumps(sync))
        return 0
    p, n = write_and_retime(a.drive_id, sync, tb)
    print(f"wrote {p}; labels re-timed: {n}")
    print(f"next: make label DRIVE={a.drive_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
