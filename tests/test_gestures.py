"""Gesture detector: double tap, hold, resting hand, multi-pad noise."""
from kolam.gestures import DOUBLE_TAP, HOLD, Gesture, GestureConfig, GestureDetector


def run(script, cfg=None, end=None, step=0.01):
    """script: list of (time, 'T' or 'R', pad). Polls every `step` seconds
    between events, the way the controller does."""
    det = GestureDetector(cfg)
    out = []
    t = 0.0
    events = sorted(script, key=lambda e: e[0])
    last = end if end is not None else (events[-1][0] + 5.0 if events else 5.0)
    i = 0
    while t <= last + 1e-9:
        while i < len(events) and events[i][0] <= t + 1e-9:
            when, kind, pad = events[i]
            out += det.touch(pad, when) if kind == "T" else det.release(pad, when)
            i += 1
        out += det.poll(t)
        t = round(t + step, 6)
    return out


def kinds(gestures):
    return [(g.kind, g.pad) for g in gestures]


# ------------------------------------------------------------- double tap
def test_double_tap_fires_once_on_second_touch_down():
    out = run([(0.00, "T", 5), (0.10, "R", 5), (0.25, "T", 5), (0.35, "R", 5)])
    assert out == [Gesture(DOUBLE_TAP, 5, 0.25)]


def test_single_tap_is_silent():
    assert run([(0.0, "T", 5), (0.1, "R", 5)]) == []


def test_two_taps_too_far_apart_are_silent():
    assert run([(0.0, "T", 5), (0.1, "R", 5), (0.9, "T", 5), (1.0, "R", 5)]) == []


def test_slow_press_then_tap_is_not_a_double_tap():
    # first press lasts longer than a tap (but shorter than a hold)
    assert run([(0.0, "T", 5), (0.5, "R", 5), (0.6, "T", 5), (0.7, "R", 5)]) == []


def test_taps_on_different_pads_are_not_a_double_tap():
    assert run([(0.0, "T", 4), (0.1, "R", 4), (0.2, "T", 5), (0.3, "R", 5)]) == []


def test_double_tap_whose_second_tap_is_held_does_not_also_fire_hold():
    out = run([(0.0, "T", 5), (0.1, "R", 5), (0.2, "T", 5), (2.0, "R", 5)])
    assert kinds(out) == [(DOUBLE_TAP, 5)]


def test_triple_tap_speaks_once():
    out = run([(0.0, "T", 5), (0.1, "R", 5), (0.2, "T", 5), (0.3, "R", 5), (0.4, "T", 5), (0.5, "R", 5)])
    assert kinds(out) == [(DOUBLE_TAP, 5)]


def test_four_taps_are_two_double_taps():
    script = []
    for n in range(4):
        script += [(n * 0.2, "T", 5), (n * 0.2 + 0.1, "R", 5)]
    assert kinds(run(script)) == [(DOUBLE_TAP, 5), (DOUBLE_TAP, 5)]


# -------------------------------------------------------------------- hold
def test_hold_fires_at_exactly_the_hold_time():
    out = run([(1.0, "T", 3), (2.5, "R", 3)])
    assert len(out) == 1
    assert (out[0].kind, out[0].pad) == (HOLD, 3)
    assert abs(out[0].t - 1.7) < 1e-9


def test_hold_released_early_is_silent():
    assert run([(0.0, "T", 3), (0.69, "R", 3)]) == []


def test_hold_fires_only_once_however_long_it_is_held():
    assert kinds(run([(0.0, "T", 3), (10.0, "R", 3)])) == [(HOLD, 3)]


def test_hold_time_does_not_depend_on_poll_rate():
    det = GestureDetector()
    det.touch(3, 1.0)
    out = det.poll(9.0)             # one very late poll
    assert kinds(out) == [(HOLD, 3)] and abs(out[0].t - 1.7) < 1e-9


def test_late_release_still_reports_the_hold_first():
    det = GestureDetector()
    det.touch(3, 0.0)
    assert kinds(det.release(3, 1.0)) == [(HOLD, 3)]   # no poll in between


def test_hold_window_restarts_when_another_pad_changes():
    # pad 4 blips (crosstalk / brushing finger) while 5 is held: 5 needs a
    # fresh 0.7 s of quiet counted from the last change.
    out = run([(0.0, "T", 5), (0.30, "T", 4), (0.40, "R", 4), (1.5, "R", 5)])
    assert kinds(out) == [(HOLD, 5)]
    assert abs(out[0].t - 1.1) < 1e-9


def test_custom_thresholds_are_respected():
    cfg = GestureConfig(hold_s=0.3)
    assert kinds(run([(0.0, "T", 1), (0.35, "R", 1)], cfg)) == [(HOLD, 1)]


# ------------------------------------------------------------ resting hand
def test_resting_pad_does_not_block_a_hold_on_another_pad():
    out = run([(0.0, "T", 7), (3.5, "T", 2), (4.5, "R", 2), (6.0, "R", 7)])
    # pad 7 itself spoke once at 0.7 s (a lone hold); afterwards it is a rest
    assert kinds(out) == [(HOLD, 7), (HOLD, 2)]


def test_resting_pad_does_not_block_a_double_tap():
    out = run([(0.0, "T", 7), (0.05, "T", 8), (4.0, "T", 2), (4.1, "R", 2), (4.2, "T", 2), (4.3, "R", 2)])
    assert kinds(out) == [(DOUBLE_TAP, 2)]


def test_release_of_resting_pad_is_ignored_entirely():
    # pad 7 rests, pad 2 is being held; lifting the resting hand at 4.0 must
    # not restart pad 2's hold window nor count as a tap.
    out = run([(0.0, "T", 7), (0.05, "T", 8), (3.6, "T", 2), (4.0, "R", 7), (4.05, "T", 7), (5.0, "R", 2)])
    held = [g for g in out if g.kind == HOLD and g.pad == 2]
    assert len(held) == 0 or abs(held[0].t - 4.3) < 1e-9
    assert all(g.kind != DOUBLE_TAP for g in out)


def test_palm_landing_on_several_pads_never_speaks():
    # three pads go down almost together and stay down for ten seconds
    out = run([(0.00, "T", 1), (0.04, "T", 2), (0.08, "T", 3), (10.0, "R", 1), (10.0, "R", 2), (10.0, "R", 3)])
    assert out == []


def test_steadying_hand_does_not_block_a_hold():
    # Two fingers of one hand come down together (so neither speaks) and stay.
    # One second later, long before they count as resting, the other hand
    # holds pad 2. Nothing else changes during that hold, so it speaks.
    out = run([(0.0, "T", 7), (0.02, "T", 8), (1.0, "T", 2), (2.5, "R", 2)])
    assert kinds(out) == [(HOLD, 2)]
    assert abs(out[0].t - 1.7) < 1e-9


def test_steadying_hand_does_not_block_a_double_tap():
    out = run([(0.0, "T", 7), (0.02, "T", 8), (1.0, "T", 2), (1.1, "R", 2), (1.2, "T", 2), (1.3, "R", 2)])
    assert kinds(out) == [(DOUBLE_TAP, 2)]


def test_second_finger_arriving_cancels_the_first_fingers_hold():
    # Pad 5 is held; 0.4 s later a second finger lands on pad 6 and stays.
    # Pad 5's quiet period restarts at that moment, and at its end pad 6 is
    # seen to have landed with it: ambiguous, so pad 5 stays silent. Pad 6,
    # held alone-and-unchanged for 0.7 s after a clearly earlier pad 5, speaks.
    out = run([(0.0, "T", 5), (0.4, "T", 6), (3.0, "R", 5), (3.0, "R", 6)])
    assert kinds(out) == [(HOLD, 6)]


def test_fingers_landing_within_the_group_window_never_speak():
    for gap in (0.0, 0.1, 0.29):
        out = run([(0.0, "T", 5), (gap, "T", 6), (5.0, "R", 5), (5.0, "R", 6)])
        assert out == [], gap


def test_resting_pads_are_reported():
    det = GestureDetector()
    det.touch(7, 0.0)
    det.touch(2, 2.9)
    assert det.resting_pads(3.1) == [7]
    assert det.down_pads() == [2, 7]


# --------------------------------------------------------- multi-pad noise
def test_sliding_across_pads_is_silent():
    script, t = [], 0.0
    for pad in (1, 2, 3, 6, 5, 4, 7, 8, 9, 8, 7, 4, 5, 6):
        script += [(t, "T", pad), (t + 0.18, "R", pad)]
        t += 0.15                   # overlapping: next pad lands before this lifts
    assert run(script) == []


def test_back_and_forth_between_two_pads_is_not_a_double_tap():
    out = run([(0.0, "T", 4), (0.1, "R", 4), (0.15, "T", 5), (0.2, "R", 5), (0.25, "T", 4), (0.35, "R", 4)])
    assert out == []


def test_simultaneous_tap_of_two_pads_twice_is_silent():
    out = run([
        (0.00, "T", 4), (0.01, "T", 5), (0.10, "R", 4), (0.11, "R", 5),
        (0.20, "T", 4), (0.21, "T", 5), (0.30, "R", 4), (0.31, "R", 5),
    ])
    assert out == []


def test_constant_chatter_on_neighbours_blocks_hold():
    script = [(0.0, "T", 5)]
    t = 0.1
    while t < 4.0:                  # a neighbour changes every 0.3 s
        script += [(t, "T", 6), (t + 0.15, "R", 6)]
        t += 0.3
    script.append((4.5, "R", 5))
    assert [g for g in run(script) if g.pad == 5] == []


def test_duplicate_and_orphan_events_are_harmless():
    det = GestureDetector()
    assert det.release(5, 0.0) == []            # release with no touch
    assert det.touch(5, 1.0) == []
    assert det.touch(5, 1.1) == []              # duplicate touch
    out = det.poll(2.0)
    assert kinds(out) == [(HOLD, 5)] and abs(out[0].t - 1.7) < 1e-9
    det.reset()
    assert det.down_pads() == []


def test_random_noise_never_crashes_and_only_reports_valid_pads():
    import random
    rng = random.Random(7)
    det = GestureDetector()
    t, down = 0.0, set()
    for _ in range(5000):
        t += rng.random() * 0.2
        pad = rng.randint(1, 9)
        if pad in down and rng.random() < 0.7:
            out = det.release(pad, t)
            down.discard(pad)
        else:
            out = det.touch(pad, t)
            down.add(pad)
        for g in out + det.poll(t):
            assert g.kind in (HOLD, DOUBLE_TAP) and 1 <= g.pad <= 9 and g.t <= t + 1e-9
