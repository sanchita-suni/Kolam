"""Deliberate-gesture detector for the 3x3 pad grid.

Reading a tactile diagram means fingers are on the plate all the time, so a
plain touch must never speak. Only two gestures do:

  double tap  two short taps on the same pad, with nothing else changing
              in between. Fires on the second touch-down.
  hold        one pad held for HOLD_S while no other pad changes. If a
              neighbour blips, the HOLD_S starts again from that moment.

Fingers that land together (within GROUP_S of each other) are a hand
arriving on the plate, not a gesture: none of them speaks.

A pad that stays down for REST_S or longer is a resting hand: it is ignored
from then on (its release is not a tap and does not disturb other pads).
Other pads that are simply being held still (a steadying hand) do not block
a gesture either, as long as they do not change while it is made.

The detector is pure: it never reads a clock. Callers pass timestamps
(seconds, monotonic) to touch(), release() and poll(), each of which
returns the list of gestures that became due.
"""
from __future__ import annotations

from dataclasses import dataclass

HOLD = "hold"
DOUBLE_TAP = "double_tap"


@dataclass(frozen=True)
class GestureConfig:
    hold_s: float = 0.7        # hold this long to hear a label
    rest_s: float = 3.0        # down this long = resting hand, ignored
    tap_max_s: float = 0.35    # a tap is a touch shorter than this
    double_gap_s: float = 0.40  # max pause between the two taps
    group_s: float = 0.30      # pads landing this close together = a hand arriving


@dataclass(frozen=True)
class Gesture:
    kind: str
    pad: int
    t: float


class _Touch:
    __slots__ = ("t0", "window_start", "consumed", "clean")

    def __init__(self, t0: float):
        self.t0 = t0
        self.window_start = t0  # start of the current "nothing else changed" window
        self.consumed = False   # already produced a gesture, or disqualified
        self.clean = True       # no other pad changed during this touch (for taps)


class GestureDetector:
    def __init__(self, config: GestureConfig | None = None):
        self.cfg = config or GestureConfig()
        self._down: dict[int, _Touch] = {}
        self._last_tap: tuple[int, float] | None = None  # (pad, release time)

    # ------------------------------------------------------------------ API
    def touch(self, pad: int, t: float) -> list[Gesture]:
        out = self._advance(t)
        if pad in self._down:           # duplicate touch without a release
            return out
        self._other_pad_changed(pad, t)
        touch = _Touch(t)
        last = self._last_tap
        self._last_tap = None
        if (
            last is not None
            and last[0] == pad
            and t - last[1] <= self.cfg.double_gap_s
            and not self._landed_with(pad, t)
        ):
            touch.consumed = True       # the second tap must not also become a hold
            out.append(Gesture(DOUBLE_TAP, pad, t))
        elif self._landed_with(pad, t):
            touch.clean = False         # landed together with other fingers
        self._down[pad] = touch
        return out

    def release(self, pad: int, t: float) -> list[Gesture]:
        out = self._advance(t)
        touch = self._down.pop(pad, None)
        if touch is None:               # release without a touch
            return out
        if t - touch.t0 >= self.cfg.rest_s:
            return out                  # resting hand lifting: ignore completely
        self._other_pad_changed(pad, t)
        if touch.clean and not touch.consumed and t - touch.t0 <= self.cfg.tap_max_s:
            self._last_tap = (pad, t)
        else:
            self._last_tap = None
        return out

    def poll(self, t: float) -> list[Gesture]:
        return self._advance(t)

    def reset(self) -> None:
        self._down.clear()
        self._last_tap = None

    def down_pads(self) -> list[int]:
        return sorted(self._down)

    def resting_pads(self, t: float) -> list[int]:
        return sorted(p for p, touch in self._down.items() if t - touch.t0 >= self.cfg.rest_s)

    # ------------------------------------------------------------ internals
    def _landed_with(self, pad: int, t: float) -> list[int]:
        """Other pads that are down and went down less than GROUP_S before time t."""
        return [
            p for p, touch in self._down.items()
            if p != pad and t - touch.t0 < self.cfg.group_s
        ]

    def _other_pad_changed(self, pad: int, t: float) -> None:
        """A non-resting pad was touched or released: restart everyone else's window."""
        for p, touch in self._down.items():
            if p != pad:
                touch.window_start = t
                touch.clean = False
        if self._last_tap is not None and self._last_tap[0] != pad:
            self._last_tap = None

    def _advance(self, t: float) -> list[Gesture]:
        """Fire holds that became due at or before t. Pad state cannot have changed
        since the last call, so the state now is the state at the fire time."""
        out = []
        for pad in sorted(self._down, key=lambda p: self._down[p].window_start):
            touch = self._down[pad]
            if touch.consumed:
                continue
            fire_t = touch.window_start + self.cfg.hold_s
            if fire_t > t:
                continue
            touch.consumed = True
            if fire_t - touch.t0 >= self.cfg.rest_s:
                continue                # it became a resting hand first
            # Every other pad still down must have been there, unchanged, since
            # well before this window began; otherwise they arrived together.
            alone = all(
                touch.window_start - other.t0 >= self.cfg.group_s
                for p, other in self._down.items() if p != pad
            )
            if alone:
                out.append(Gesture(HOLD, pad, fire_t))
        return out
