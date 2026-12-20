"""Microphone handling: command listening and answer recording.

One thread reads 30 ms blocks from a microphone object and is always in one
of two modes:

  command  cut the stream into short utterances, transcribe each one and
           report the text. Muted while the station itself is speaking, so
           it never hears its own voice as a command.
  answer   record everything until Space, a long silence or the time limit,
           showing a live partial transcript, then transcribe the whole
           recording once and report it.

The microphone object only needs start(), stop() and read(timeout) returning
(timestamp, block) or None. The live one wraps sounddevice; the dry run
uses ScriptedMic to play prepared audio into the same code path.
"""
from __future__ import annotations

import queue
import threading
import time

import numpy as np

from . import config
from .vad import EnergyGate, UtteranceSegmenter, rms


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
        self.is_speaking = is_speaking
        self.post = post
        self.block_s = config.MIC_BLOCK / config.MIC_RATE
        self.gate = EnergyGate(config.VAD_MIN_RMS, config.VAD_FLOOR_RATIO)
        self.segmenter = UtteranceSegmenter(
            self.gate, self.block_s, config.COMMAND_END_SILENCE_S,
            config.COMMAND_MIN_S, config.COMMAND_MAX_S,
        )
        self._lock = threading.Lock()
        self._running = True
        self._answer_request = None     # (mode, start time) set by start_answer()
        self._stop_request = False
        self._mute_until = 0.0
        self.level = 0.0                # latest loudness, for the on-screen meter
        self.in_speech = False

    # ------------------------------------------------- called by the controller
    def start_answer(self, mode: str) -> None:
        with self._lock:
            self._answer_request = (mode, time.monotonic())
            self._stop_request = False

    def stop_answer(self) -> None:
        with self._lock:
            self._stop_request = True

    def shutdown(self) -> None:
        self._running = False

    # -------------------------------------------------------------- the thread
    def run(self):
        self.mic.start()
        try:
            while self._running:
                with self._lock:
                    request, self._answer_request = self._answer_request, None
                if request is not None:
                    self._record_answer(*request)
                    self.segmenter.reset()
                    continue
                item = self.mic.read(0.1)
                if item is None:
                    continue
                stamp, block = item
                self.level = rms(block)
                if self.is_speaking():
                    self._mute_until = time.monotonic() + config.MUTE_TAIL_S
                if stamp < self._mute_until:
                    self.segmenter.reset()
                    self.in_speech = False
                    continue
                blocks = self.segmenter.feed(block)
                self.in_speech = self.segmenter._active
                if blocks:
                    if self.is_speaking():      # the station started talking over it
                        continue
                    audio = np.concatenate(blocks)
                    try:
                        text = self.stt.transcribe_command(audio)
                    except Exception as exc:    # noqa: BLE001 - keep listening whatever happens
                        self.post("error", where="command transcription", message=str(exc))
                        continue
                    self.post("utterance", text=text, seconds=round(len(audio) / config.MIC_RATE, 2))
        finally:
            self.mic.stop()

    def _record_answer(self, mode: str, started: float) -> None:
        skip_before = started + 0.12            # do not record the tail of the beep
        blocks: list = []
        speech_seen = False
        silence_s = 0.0
        speech_s = 0.0
        last_partial = time.monotonic()
        reason = "limit"
        gate = EnergyGate(config.VAD_MIN_RMS, config.VAD_FLOOR_RATIO)
        gate.floor = self.gate.floor
        self.post("recording_started", mode=mode)
        while self._running:
            with self._lock:
                if self._stop_request:
                    self._stop_request = False
                    reason = "space"
                    break
            item = self.mic.read(0.1)
            if item is None:
                continue
            stamp, block = item
            if stamp < skip_before:
                continue
            blocks.append(block)
            self.level = rms(block)
            total_s = len(blocks) * self.block_s
            if gate.is_speech(self.level):
                speech_seen = True
                speech_s += self.block_s
                silence_s = 0.0
            else:
                silence_s += self.block_s
            self.in_speech = silence_s < 0.3 and speech_seen
            if speech_seen and silence_s >= config.ANSWER_END_SILENCE_S:
                reason = "silence"
                break
            if not speech_seen and total_s >= config.ANSWER_NO_SPEECH_S:
                reason = "no_speech"
                break
            if total_s >= config.ANSWER_MAX_S:
                reason = "limit"
                break
            now = time.monotonic()
            if speech_seen and total_s <= 45.0 and now - last_partial >= config.PARTIAL_EVERY_S:
                try:
                    text, _ = self.stt.transcribe_answer(np.concatenate(blocks))
                    self.post("partial", text=text)
                except Exception as exc:        # noqa: BLE001 - a failed preview must not lose the answer
                    self.post("error", where="live transcript", message=str(exc))
                last_partial = time.monotonic()
        self.in_speech = False
        audio = np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)
        seconds = round(len(audio) / config.MIC_RATE, 2)
        self.post("recording_ended", reason=reason, seconds=seconds)
        text, latency = "", 0.0
        if speech_s >= 0.2:
            try:
                text, latency = self.stt.transcribe_answer(audio)
            except Exception as exc:            # noqa: BLE001
                self.post("error", where="answer transcription", message=str(exc))
        self.post("recording_done", text=text, audio=audio, seconds=seconds,
                  latency=round(latency, 3), mode=mode, reason=reason)
