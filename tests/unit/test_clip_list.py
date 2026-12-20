import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from clip_list import english_clips  # noqa: E402


def test_tier1_english_clip_count_is_53():
    clips = english_clips()
    assert len(clips) == 53  # SPEC §7.6: A 24, B 6, D 7, E 4, F 7, G 5
    assert len({c["id"] for c in clips}) == 53
    by = {}
    for c in clips:
        by[c["group"]] = by.get(c["group"], 0) + 1
    assert by == {"A": 24, "B": 6, "D": 7, "E": 4, "F": 7, "G": 5}


def test_first_call_text():
    t = {c["id"]: c["text"] for c in english_clips()}
    assert t["a_100_15"] == "Speed breaker in 100 metres. Slow to 15."
    assert t["d_warnings_on"] == "Warnings on. Offline pack ready."


def test_mp3_duration_from_frame_headers():
    from clips_polly import mp3_duration_ms
    # 250 hand-built MPEG-2 layer III frames, 24 kHz, 32 kbps: 576 samples each -> 6.000 s
    frame = bytes([0xFF, 0xF3, 0x44, 0xC4]) + bytes(92)  # 96-byte frames
    assert mp3_duration_ms(frame * 250) == 6000
    id3 = b"ID3" + bytes([4, 0, 0, 0, 0, 0, 10]) + bytes(10)
    assert mp3_duration_ms(id3 + frame * 25) == 600
