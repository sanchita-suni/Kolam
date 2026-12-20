"""Microphone handling: push to talk.

One thread reads 30 ms blocks from a microphone object all the time (which
keeps the level meter alive). Between start_talk() and stop_talk() it keeps
the audio; on stop it transcribes the whole of it once and posts exactly one
"utterance" event, with empty text if nothing was said.

The microphone object only needs start(), stop() and read(timeout) returning
(timestamp, block) or None. The live one wraps sounddevice; ScriptedMic
plays prepared audio into the same code path.
"""
from __future__ import annotations

import queue
import threading
import time

import numpy as np

from . import config
from .vad import rms


class LiveMic:
    def __init__(self, device=None, rate=config.MIC_RATE, block=config.MIC_BLOCK):
        self.device, self.rate, self.block = device, rate, block
        self._queue: queue.Queue = queue.Queue()
        self._stream = None
        self.overflows = 0

    def _callback(self, indata, frames, time_info, status):
        if status and status.input_overflow:
            self.overflows += 1
        self._queue.put((time.monotonic(), indata[:, 0].copy()))

    def start(self):
        import sounddevice as sd
        self._stream = sd.InputStream(
            samplerate=self.rate, blocksize=self.block, channels=1, dtype="float32",
            device=self.device, callback=self._callback,
        )
        self._stream.start()

    def stop(self):
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def read(self, timeout):
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None


class ScriptedMic:
    """A fake microphone that runs in real time. It produces quiet room noise
    until say() is called, then plays that audio as if someone were speaking."""

    def __init__(self, rate=config.MIC_RATE, block=config.MIC_BLOCK, noise=0.0008):
        self.rate, self.block, self.noise = rate, block, noise
        self._queue: queue.Queue = queue.Queue()
        self._pending = np.zeros(0, dtype=np.float32)
        self._lock = threading.Lock()
        self._running = False
        self._thread = None
        self._rng = np.random.default_rng(1)

    def say(self, audio) -> float:
        audio = np.asarray(audio, dtype=np.float32)
        with self._lock:
            self._pending = np.concatenate([self._pending, audio])
        return len(audio) / self.rate

    def busy(self) -> bool:
        with self._lock:
            return len(self._pending) > 0

    def _pump(self):
        period = self.block / self.rate
        next_t = time.monotonic()
        while self._running:
            block = (self._rng.standard_normal(self.block) * self.noise).astype(np.float32)
            with self._lock:
                n = min(self.block, len(self._pending))
                if n:
                    block[:n] += self._pending[:n]
                    self._pending = self._pending[n:]
            self._queue.put((time.monotonic(), block))
            next_t += period
            delay = next_t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.monotonic()

    def start(self):
        self._running = True
        self._thread = threading.Thread(target=self._pump, name="scripted-mic", daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)

    def read(self, timeout):
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None


class Listener(threading.Thread):
    def __init__(self, mic, transcriber, is_speaking, post):
        super().__init__(name="listener", daemon=True)
        self.mic = mic
        self.stt = transcriber
        self.is_speaking = is_speaking  # kept for the controller's factory signature
        self.post = post
        self.block_s = config.MIC_BLOCK / config.MIC_RATE
        self._lock = threading.Lock()
        self._running = True
        self._talk_from = None          # set while the talk key is held: keep audio from this time on
        self._stop_request = False
        self._blocks: list = []
        self.level = 0.0                # latest loudness, for the on-screen meter
        self.in_speech = False

    # ------------------------------------------------- called by the controller
    def start_talk(self) -> None:
        with self._lock:
            self._talk_from = time.monotonic() + config.TALK_SKIP_S    # skip the "microphone on" tone
            self._stop_request = False
            self._blocks = []

    def stop_talk(self) -> None:
        with self._lock:
            if self._talk_from is not None:
                self._stop_request = True

    def shutdown(self) -> None:
        self._running = False

    # -------------------------------------------------------------- the thread
    def run(self):
        self.mic.start()
        try:
            while self._running:
                item = self.mic.read(0.05)
                with self._lock:
                    talk_from, stop = self._talk_from, self._stop_request
                if item is not None:
                    stamp, block = item
                    self.level = rms(block)
                    if talk_from is not None and stamp >= talk_from:
                        self._blocks.append(block)
                self.in_speech = talk_from is not None and self.level >= config.VAD_MIN_RMS
                if talk_from is None:
                    continue
                too_long = len(self._blocks) * self.block_s >= config.TALK_MAX_S
                if stop or too_long:
                    with self._lock:
                        self._talk_from = None
                        self._stop_request = False
                        blocks, self._blocks = self._blocks, []
                    self.in_speech = False
                    self._finish(blocks, "limit" if too_long and not stop else "released")
        finally:
            self.mic.stop()

    def _finish(self, blocks: list, reason: str) -> None:
        audio = np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)
        seconds = round(len(audio) / config.MIC_RATE, 2)
        loudest = max((rms(block) for block in blocks), default=0.0)
        text, latency, skipped = "", 0.0, ""
        if seconds < config.TALK_MIN_S:
            skipped = "too short"
        elif loudest < config.VAD_MIN_RMS:
            skipped = "silent"
        else:
            try:
                text, latency = self.stt.transcribe_answer(audio)
            except Exception as exc:    # noqa: BLE001 - keep listening whatever happens
                self.post("error", where="transcription", message=str(exc))
                skipped = "error"
        self.post("utterance", text=text, audio=audio, seconds=seconds, latency=round(latency, 3),
                  reason=reason, skipped=skipped)
