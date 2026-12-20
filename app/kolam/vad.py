"""Energy gate: decides, block by block, whether someone is speaking.

Pure arithmetic on a stream of loudness values, so it can be unit tested.
The room's noise floor is followed slowly; speech is anything clearly
louder than the room.
"""
from __future__ import annotations

import numpy as np


def rms(block) -> float:
    block = np.asarray(block, dtype=np.float32)
    if block.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(block * block)))


class EnergyGate:
    def __init__(self, min_rms: float, floor_ratio: float):
        self.min_rms = min_rms
        self.floor_ratio = floor_ratio
        self.floor = min_rms / floor_ratio

    @property
    def threshold(self) -> float:
        return max(self.min_rms, self.floor * self.floor_ratio)

    def is_speech(self, level: float) -> bool:
        speech = level >= self.threshold
        if speech:
            self.floor += (level - self.floor) * 0.002    # creep up: adapts to a room that got louder
        else:
            self.floor += (level - self.floor) * 0.05     # follow the quiet quickly
        return speech


class UtteranceSegmenter:
    """Cuts a block stream into utterances for command listening.

    feed() returns None, or the list of blocks of a finished utterance
    (with a little audio from before the first loud block).
    """

    def __init__(self, gate: EnergyGate, block_s: float, end_silence_s: float,
                 min_s: float, max_s: float, pre_roll_s: float = 0.3):
        self.gate = gate
        self.block_s = block_s
        self.end_silence_s = end_silence_s
        self.min_s = min_s
        self.max_s = max_s
        self.pre_n = max(1, int(round(pre_roll_s / block_s)))
        self.reset()

    def reset(self) -> None:
        self._pre: list = []
        self._blocks: list = []
        self._speech_s = 0.0
        self._silence_s = 0.0
        self._active = False

    def feed(self, block):
        speech = self.gate.is_speech(rms(block))
        if not self._active:
            if not speech:
                self._pre.append(block)
                del self._pre[:-self.pre_n]
                return None
            self._active = True
            self._blocks = self._pre + [block]
            self._pre = []
            self._speech_s = self.block_s
            self._silence_s = 0.0
            return None
        self._blocks.append(block)
        if speech:
            self._speech_s += self.block_s
            self._silence_s = 0.0
        else:
            self._silence_s += self.block_s
        total = len(self._blocks) * self.block_s
        if self._silence_s >= self.end_silence_s or total >= self.max_s:
            blocks, spoken = self._blocks, self._speech_s
            self.reset()
            return blocks if spoken >= self.min_s else None
        return None
