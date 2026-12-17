"""The Tier 1 English clip list (SPEC §7.6; ids per docs/CONTRACTS.md §6). Pure: no I/O, no AWS."""
from __future__ import annotations

DISTANCES = (100, 150, 200, 300)
SPEEDS = (10, 15, 20, 25, 30, 40)
SYSTEM = {
    "warnings_on": "Warnings on. Offline pack ready.",
    "no_data": "No hazard data on this road. Drive carefully.",
    "gps_weak": "GPS weak. Warnings paused.",
    "gps_back": "GPS back. Warnings on.",
    "pack_old": "Hazard map is over a week old.",
    "rec_started": "Recording started.",
    "rec_saved": "Recording saved.",
}


def english_clips() -> list[dict]:
    """53 clips: A 24, B 6, D 7, E 4, F 7 (breaker lines only), G 5. Potholes wait for F3, Hindi for F11."""
    c: list[dict] = []
    for d in DISTANCES:
        for s in SPEEDS:
            c.append({"id": f"a_{d}_{s}", "group": "A", "text": f"Speed breaker in {d} metres. Slow to {s}."})
    for s in SPEEDS:
        c.append({"id": f"b_{s}", "group": "B", "text": f"Slow to {s}."})
    for k, t in SYSTEM.items():
        c.append({"id": f"d_{k}", "group": "D", "text": t})
    for d in DISTANCES:
        c.append({"id": f"e_{d}", "group": "E", "text": f"Speed breaker in {d} metres. Slow down."})
    for s in SPEEDS:
        c.append({"id": f"f_{s}", "group": "F", "text": f"Speed breaker ahead. Slow to {s}."})
    c.append({"id": "f_slow", "group": "F", "text": "Speed breaker ahead. Slow down."})
    for d in DISTANCES:
        c.append({"id": f"g_{d}", "group": "G", "text": f"Bump in {d} metres. Slow down."})
    c.append({"id": "g_ahead", "group": "G", "text": "Bump ahead. Slow down."})
    for x in c:
        x["language"] = "en-IN"
    return c


if __name__ == "__main__":
    import json
    print(json.dumps(english_clips(), indent=1))
