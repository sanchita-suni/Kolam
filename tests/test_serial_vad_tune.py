import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from kolam.sources import SerialSource, parse_line
from kolam.vad import EnergyGate, UtteranceSegmenter
import tune


@pytest.mark.parametrize("line,expected", [
    ("T,1", ("T", 1)), ("R,9", ("R", 9)), ("T,5\r", ("T", 5)), ("  R,3  ", ("R", 3)),
])
def test_event_lines_parse(line, expected):
    assert parse_line(line) == expected


@pytest.mark.parametrize("line", [
    "", "T,0", "T,10", "X,1", "T1", "T,a", "# CAL OK", "V,1,2,3", "T,1,2", "t,1", "R,", "T,5 garbage",
])
def test_everything_else_is_ignored(line):
    assert parse_line(line) is None


class FakeController:
    def __init__(self):
        self.calls = []

    def touch(self, pad):
        self.calls.append(("T", pad))

    def release(self, pad):
        self.calls.append(("R", pad))

    def post(self, kind, **data):
        self.calls.append((kind, data.get("text")))


def test_serial_source_turns_lines_into_touches_and_tracks_what_is_down():
    ctl = FakeController()
    src = SerialSource(ctl, port="COM_TEST")
    for line in ["# KOLAM pads v1 sensor=MPR121", "# CAL OK", "T,4", "V,1,2", "T,7", "R,4", "junk", "# ERR sensor not found"]:
        src._handle(line)
    assert ctl.calls == [
        ("source_status", "Board calibrated"), ("T", 4), ("T", 7), ("R", 4),
        ("source_status", "Board: ERR sensor not found"),
    ]
    assert src._down == {7}
    assert src.send("CAL") is False         # not connected: refuses instead of crashing


def block(level, n=480):
    return np.full(n, level, dtype=np.float32)


def make_segmenter():
    return UtteranceSegmenter(EnergyGate(0.006, 3.0), block_s=0.03, end_silence_s=0.6, min_s=0.25, max_s=6.0)


def feed(seg, level, seconds):
    out = []
    for _ in range(int(round(seconds / 0.03))):
        result = seg.feed(block(level))
        if result:
            out.append(result)
    return out


def test_segmenter_cuts_one_utterance_after_trailing_silence():
    seg = make_segmenter()
    assert feed(seg, 0.001, 1.0) == []
    assert feed(seg, 0.1, 0.6) == []
    done = feed(seg, 0.001, 1.0)
    assert len(done) == 1
    seconds = len(done[0]) * 0.03
    assert 1.2 < seconds < 1.7              # pre-roll + speech + the closing silence


def test_segmenter_drops_clicks_and_room_noise():
    seg = make_segmenter()
    assert feed(seg, 0.002, 2.0) == []      # steady quiet room
    assert feed(seg, 0.2, 0.09) == []       # a click, too short to be speech
    assert feed(seg, 0.002, 1.5) == []


def test_segmenter_forces_an_end_on_endless_sound():
    seg = make_segmenter()
    done = feed(seg, 0.1, 7.0)
    assert len(done) == 1 and len(done[0]) * 0.03 <= 6.05


def test_gate_adapts_to_a_noisier_room():
    gate = EnergyGate(0.006, 3.0)
    assert gate.is_speech(0.02)             # loud compared with a silent room
    for _ in range(400):
        gate.is_speech(0.004)               # the room turns out to have a steady hum
    assert gate.threshold > 0.011
    assert not gate.is_speech(0.01) and gate.is_speech(0.05)


def test_tune_parses_raw_lines():
    line = "V," + ",".join(str(n) for n in range(100, 109)) + "," + ",".join(str(n) for n in range(9))
    raw, delta = tune.parse_raw(line)
    assert raw == list(range(100, 109)) and delta == list(range(9))
    assert tune.parse_raw("T,1") is None and tune.parse_raw("V,1,2,3") is None
    assert tune.parse_raw("V," + ",".join(["x"] * 18)) is None


def test_tune_suggests_thresholds_between_noise_and_touch():
    noise = [1] * 9
    peak = [21, 21, 21, 21, 21, 21, 21, 4, 0]
    touch, release, warnings = tune.suggest(noise, peak)
    assert touch[0] == 11 and release[0] == 5
    assert all(r < t for t, r in zip(touch, release))
    assert any("pad 8" in w and "weak" in w for w in warnings)
    assert any("pad 9" in w and "never touched" in w for w in warnings)
