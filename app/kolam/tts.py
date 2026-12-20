"""Text to speech: Piper voice, interruptible playback.

Speaker.say() returns at once. A newer say() cuts off whatever is playing.
Every utterance ends with exactly one on_done(tag, completed) call.
Sentences are synthesised one at a time and cached, so pad labels (warmed
at start-up) begin playing with no noticeable delay.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import numpy as np

from . import config

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


class PiperSynth:
    def __init__(self, voice: str | None = None, models_dir=None, length_scale: float | None = None):
        from piper_tts import PiperVoice, SynthesisConfig

        self.name = voice or config.TTS_VOICE
        path = Path(models_dir or config.MODELS_DIR) / "piper" / f"{self.name}.onnx"
        if not path.is_file():
            raise FileNotFoundError(f"Piper voice '{self.name}' is not in {path.parent}. Run:  python app/setup_models.py")
        self._voice = PiperVoice.load(str(path))
        self._make_config = SynthesisConfig
        self._length_scale = length_scale or config.TTS_LENGTH_SCALE
        self._config = SynthesisConfig(length_scale=self._length_scale, volume=config.TTS_VOLUME)
        self.rate = int(self._voice.config.sample_rate)

    def set_speed(self, speed: float) -> None:
        """1.0 is the normal speaking rate; 1.3 is 30 % faster."""
        self._config = self._make_config(length_scale=self._length_scale / speed, volume=config.TTS_VOLUME)

    def __call__(self, text: str) -> np.ndarray:
        parts = [chunk.audio_float_array for chunk in self._voice.synthesize(text, syn_config=self._config)]
        if not parts:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(parts).astype(np.float32)


class SoundDeviceSink:
    """Plays through a sound card. The stream stays open between utterances so
    the first syllable is never clipped by the device waking up."""

    def __init__(self, rate: int, device=None):
        import sounddevice as sd
        self.rate = rate
        self._stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", device=device, latency="low")
        self._stream.start()

    def write(self, block: np.ndarray) -> None:
        self._stream.write(block.reshape(-1, 1))

    def flush(self) -> None:
        """Drop whatever is still buffered (used when speech is interrupted)."""
        self._stream.abort()
        self._stream.start()

    def close(self) -> None:
        self._stream.abort()
        self._stream.close()


class NullSink:
    """Plays to nowhere, in real time. Used by the dry run and by --mute."""

    def __init__(self, rate: int, realtime: bool = True):
        self.rate = rate
        self.realtime = realtime
        self.seconds_played = 0.0

    def write(self, block: np.ndarray) -> None:
        seconds = len(block) / self.rate
        self.seconds_played += seconds
        if self.realtime:
            time.sleep(seconds)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


def make_beep(rate: int, freq: float = 880.0, seconds: float = 0.18, volume: float = 0.25) -> np.ndarray:
    t = np.arange(int(rate * seconds)) / rate
    tone = np.sin(2 * np.pi * freq * t) * volume
    ramp = int(rate * 0.01)
    env = np.ones_like(tone)
    env[:ramp] = np.linspace(0, 1, ramp)
    env[-ramp:] = np.linspace(1, 0, ramp)
    return (tone * env).astype(np.float32)


def _tone(rate: int, freqs, seconds: float, volume: float = 0.22) -> np.ndarray:
    """A tone that glides through the given frequencies (one frequency = steady)."""
    n = int(rate * seconds)
    freq = np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(freqs)), freqs)
    tone = np.sin(2 * np.pi * np.cumsum(freq) / rate) * volume
    ramp = max(1, int(rate * 0.012))
    env = np.ones(n)
    env[:ramp] = np.linspace(0, 1, ramp)
    env[-ramp:] = np.linspace(1, 0, ramp)
    return (tone * env).astype(np.float32)


def make_earcons(rate: int) -> dict:
    """open: rising (microphone on)   close: falling (microphone off)
    ok: short and high (command recognised)   low: nothing understood"""
    return {
        "open": _tone(rate, (520, 880), 0.16),
        "close": _tone(rate, (880, 520), 0.16),
        "ok": _tone(rate, (1175,), 0.07),
        "low": _tone(rate, (196,), 0.28, volume=0.3),
    }


class Speaker(threading.Thread):
    BLOCK_S = 0.04

    def __init__(self, synth, sink, on_done=None):
        super().__init__(name="speaker", daemon=True)
        self.synth = synth
        self.sink = sink
        self.on_done = on_done or (lambda tag, completed: None)
        self._cache: dict[str, np.ndarray] = {}
        self._cache_lock = threading.Lock()
        self._cond = threading.Condition()
        self._pending = None            # (generation, kind, payload, tag, done event)
        self._generation = 0
        self._busy = False
        self._running = True
        self._beep = make_beep(sink.rate)
        self._earcons = make_earcons(sink.rate)
        self.volume = 1.0               # gain on everything played (louder / softer)
        self.speed = 1.0                # speaking rate (faster / slower)
        self._gap = np.zeros(int(sink.rate * 0.12), dtype=np.float32)

    # ------------------------------------------------------------------ API
    def say(self, text: str, tag: str, earcon: str | None = None) -> None:
        """Speak; with earcon, that tone is played first as part of the same item."""
        self._submit("text", (self._earcons.get(earcon), text), tag, None)

    def earcon(self, name: str) -> None:
        """Play a tone on its own (cuts off whatever is playing)."""
        self._submit("audio", self._earcons[name], None, None)

    def change_volume(self, direction: int) -> float:
        factor = config.VOLUME_STEP if direction > 0 else 1 / config.VOLUME_STEP
        self.volume = round(min(config.VOLUME_MAX, max(config.VOLUME_MIN, self.volume * factor)), 3)
        return self.volume

    def change_speed(self, direction: int) -> float:
        speed = self.speed + (config.RATE_STEP if direction > 0 else -config.RATE_STEP)
        speed = round(min(config.RATE_MAX, max(config.RATE_MIN, speed)), 3)
        if speed != self.speed and hasattr(self.synth, "set_speed"):
            self.synth.set_speed(speed)
            with self._cache_lock:
                self._cache.clear()     # cached sentences were made at the old speed
        self.speed = speed
        return self.speed

    def beep(self, timeout: float = 2.0) -> None:
        """Play the record beep and wait until it has finished."""
        done = threading.Event()
        self._submit("audio", self._beep, None, done)
        done.wait(timeout)

    def stop_speaking(self) -> None:
        self._submit("audio", np.zeros(0, dtype=np.float32), None, None)

    def is_speaking(self) -> bool:
        return self._busy

    def warm(self, texts) -> None:
        """Synthesise in advance (pad labels, fixed prompts)."""
        for text in texts:
            for sentence in self._sentences(text):
                self._audio_for(sentence)

    def shutdown(self) -> None:
        with self._cond:
            self._running = False
            self._generation += 1
            self._cond.notify_all()

    # ------------------------------------------------------------ internals
    def _submit(self, kind, payload, tag, done) -> None:
        with self._cond:
            previous = self._pending
            self._generation += 1
            self._pending = (self._generation, kind, payload, tag, done)
            self._busy = True
            self._cond.notify_all()
        if previous is not None:        # replaced before it even started
            self._finish(previous, completed=False)

    def _finish(self, item, completed: bool) -> None:
        _gen, _kind, _payload, tag, done = item
        if done is not None:
            done.set()
        if tag is not None:
            self.on_done(tag, completed)

    @staticmethod
    def _sentences(text: str) -> list[str]:
        return [s for s in _SENTENCE.split(text.strip()) if s]

    def _audio_for(self, sentence: str) -> np.ndarray:
        with self._cache_lock:
            audio = self._cache.get(sentence)
        if audio is None:
            audio = self.synth(sentence)
            with self._cache_lock:
                if len(self._cache) > 400:
                    self._cache.clear()
                self._cache[sentence] = audio
        return audio

    def _play(self, audio: np.ndarray, gen: int) -> bool:
        step = max(1, int(self.sink.rate * self.BLOCK_S))
        for start in range(0, len(audio), step):
            if gen != self._generation:
                self.sink.flush()
                return False
            block = audio[start:start + step]
            if self.volume != 1.0:
                block = np.clip(block * self.volume, -1.0, 1.0).astype(np.float32)
            self.sink.write(block)
        return gen == self._generation

    def run(self):
        while True:
            with self._cond:
                while self._running and self._pending is None:
                    self._busy = False
                    self._cond.wait()
                if not self._running:
                    self._busy = False
                    return
                item, self._pending = self._pending, None
            gen, kind, payload, _tag, _done = item
            completed = True
            try:
                if kind == "audio":
                    completed = self._play(payload, gen)
                else:
                    tone, text = payload
                    if tone is not None and not self._play(np.concatenate([tone, self._gap]), gen):
                        completed = False
                    sentences = self._sentences(text) if completed else []
                    for n, sentence in enumerate(sentences):
                        if gen != self._generation:
                            completed = False
                            break
                        audio = self._audio_for(sentence)
                        if n < len(sentences) - 1:
                            audio = np.concatenate([audio, self._gap])
                        if not self._play(audio, gen):
                            completed = False
                            break
            except Exception as exc:    # noqa: BLE001 - a sound card hiccup must not kill the thread
                completed = False
                print(f"speaker error: {exc}")
            self._finish(item, completed)
