import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import clips_local as cl  # noqa: E402
from clip_list import english_clips  # noqa: E402

# A RECONSTRUCTED `say -v '?'` listing in the documented layout (name, locale, "# sample sentence"). Not captured on a
# Mac (these tests run on Linux): UNVERIFIED against the owner's macOS version.
SAY_LIST = """\
Albert              en_US    # Hello! My name is Albert.
Bad News            en_US    # Hello! My name is Bad News.
Eddy (English (UK)) en_GB    # Hello! My name is Eddy.
Lekha               hi_IN    # नमस्ते, मेरा नाम लेखा है।
Rishi               en_IN    # Hello! My name is Rishi.
Veena               en_IN    # Hello! My name is Veena.
"""

# A RECONSTRUCTED `afinfo` report for an AAC .m4a (the layout of afinfo's output; the numbers are parser input only,
# not a measurement of any clip). UNVERIFIED: re-capture one on the Mac and replace this fixture.
AFINFO = """\
File:           /tmp/a_100_15.m4a
File type ID:   mp4f
Num Tracks:     1
----
Data format:     1 ch,  22050 Hz, aac (0x00000000) 0 bits/channel, 0 bytes/packet, 1024 frames/packet, 0 bytes/frame
                no channel layout.
estimated duration: 2.391474 sec
audio bytes: 18837
audio packets: 53
bit rate: 63024 bits per second
packet size upper bound: 371
audio data file offset: 44
optimized
----
"""


def test_refuses_off_macos():
    for p in ("linux", "win32"):
        with pytest.raises(cl.Refusal, match="needs macOS"):
            cl.check_platform(p)
    cl.check_platform("darwin")  # no exception


def test_main_refuses_on_this_platform_with_exit_2(capsys):
    if sys.platform == "darwin":
        pytest.skip("on macOS main() would render clips")
    assert cl.main([]) == 2
    assert "needs macOS" in capsys.readouterr().err


def test_voice_listing_and_choice():
    v = cl.parse_voices(SAY_LIST)
    assert ("Rishi", "en_IN") in v and ("Bad News", "en_US") in v and ("Eddy (English (UK))", "en_GB") in v
    assert cl.pick_voice(v) == "Rishi"
    no_rishi = [x for x in v if x[0] != "Rishi"]
    assert cl.pick_voice(no_rishi) == "Veena"  # first en_IN voice
    assert cl.pick_voice([x for x in no_rishi if x[1] != "en_IN"]) is None  # hi_IN alone does not count


def test_afinfo_duration_parsing():
    assert cl.parse_afinfo_duration_ms(AFINFO) == 2391
    assert cl.parse_afinfo_duration_ms("estimated duration: 3 sec") == 3000
    with pytest.raises(ValueError):
        cl.parse_afinfo_duration_ms("File: x\naudio bytes: 1\n")


def test_manifest_shape_matches_the_contract():
    clips = english_clips()
    entries = [cl.clip_entry(c, b"\x00\x01" * (i + 1), 1000 + i, "Rishi") for i, c in enumerate(clips)]
    m = cl.build_manifest(entries)
    assert m["schema"] == "sba.voice/1" and m["engine"] == "macos-say"
    assert len(m["clips"]) == 53
    e = m["clips"][0]
    assert set(e) == {"id", "language", "text", "voice", "engine", "duration_ms", "bytes", "sha256", "file", "mime"}
    assert e["file"] == f"voice/en-IN/{e['id']}.m4a" and e["mime"] == "audio/mp4" and e["engine"] == "macos-say"
    assert e["bytes"] == 2 and len(e["sha256"]) == 64 and e["language"] == "en-IN"
    json.dumps(m, allow_nan=False)


def test_existing_polly_manifest_is_detected(tmp_path):
    p = tmp_path / "manifest.json"
    assert cl.existing_engine(p) is None
    p.write_text(json.dumps({"schema": "sba.voice/1", "engine": "polly-neural", "clips": []}))
    assert cl.existing_engine(p) == "polly-neural"
