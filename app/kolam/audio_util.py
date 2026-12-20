"""Small audio helpers shared by the tools."""
from __future__ import annotations

import wave

import numpy as np


def resample(audio, src_rate: int, dst_rate: int) -> np.ndarray:
    """Linear-interpolation resampler. Good enough to feed test speech to Whisper."""
    audio = np.asarray(audio, dtype=np.float32)
    if src_rate == dst_rate or len(audio) == 0:
        return audio
    n_out = int(round(len(audio) * dst_rate / src_rate))
    x_out = np.arange(n_out) * (src_rate / dst_rate)
    return np.interp(x_out, np.arange(len(audio)), audio).astype(np.float32)


def read_wav(path, rate: int = 16000) -> np.ndarray:
    with wave.open(str(path), "rb") as handle:
        if handle.getsampwidth() != 2:
            raise ValueError("only 16-bit WAV files are supported")
        data = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
        if handle.getnchannels() > 1:
            data = data.reshape(-1, handle.getnchannels()).mean(axis=1)
        return resample(data, handle.getframerate(), rate)


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """(word errors, reference word count), ignoring case and punctuation."""
    import re

    def words(text):
        return re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()

    ref, hyp = words(reference), words(hypothesis)
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, start=1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, start=1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[len(hyp)], len(ref)
