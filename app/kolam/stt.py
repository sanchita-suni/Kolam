"""Speech to text with faster-whisper (GPU, English only, fully offline)."""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

from . import config

COMMAND_HINT = "Answer. Submit. Start again. Change the last sentence. Repeat the question."


def add_cuda_dll_dirs() -> list:
    """The CUDA libraries come from pip wheels (nvidia-cublas-cu12, nvidia-cudnn-cu12).
    Windows does not search there by itself."""
    added = []
    if os.name != "nt":
        return added
    for base in sys.path:
        root = Path(base) / "nvidia"
        if not root.is_dir():
            continue
        for bin_dir in root.glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
            added.append(str(bin_dir))
    return added


def model_path(name: str, models_dir=None) -> Path:
    return Path(models_dir or config.MODELS_DIR) / "whisper" / name


class Transcriber:
    def __init__(self, model: str | None = None, device: str = "cuda",
                 compute_type: str | None = None, models_dir=None, log=print):
        add_cuda_dll_dirs()
        os.environ.setdefault("HF_HUB_OFFLINE", "1")     # never look anything up online
        from faster_whisper import WhisperModel

        self.name = model or config.STT_MODEL
        self.device = device
        self.compute_type = compute_type or config.STT_COMPUTE_TYPE
        self._lock = threading.Lock()
        self._suppress = [-1]
        path = model_path(self.name, models_dir)
        if not (path / "model.bin").is_file():
            raise FileNotFoundError(
                f"Whisper model '{self.name}' is not in {path}. Run:  python app/setup_models.py"
            )
        try:
            self.model = WhisperModel(str(path), device=device, compute_type=self.compute_type,
                                      local_files_only=True)
            self._set_suppress()
            self._warm_up()                                    # also proves the GPU really works
        except Exception as exc:                               # noqa: BLE001 - any CUDA failure
            if device != "cuda":
                raise
            fallback = config.STT_FALLBACK_CPU_MODEL
            log(f"WARNING: GPU speech recognition failed ({exc}). Falling back to '{fallback}' on the CPU; "
                f"this is slower and less accurate.")
            fb_path = model_path(fallback, models_dir)
            if not (fb_path / "model.bin").is_file():
                raise
            self.name, self.device, self.compute_type = fallback, "cpu", "int8"
            self.model = WhisperModel(str(fb_path), device="cpu", compute_type="int8", local_files_only=True)
            self._set_suppress()
            self._warm_up()

    def _set_suppress(self) -> None:
        """Whisper likes to turn spoken numbers into digits ("lamp 1", "0.5 amps").
        Banning every token that contains a digit makes it write the words that
        were actually said ("lamp one", "zero point five amps")."""
        self._suppress = [-1]
        if config.STT_SPELL_NUMBERS:
            vocab = self.model.hf_tokenizer.get_vocab()
            self._suppress += sorted(i for token, i in vocab.items() if any(ch.isdigit() for ch in token))

    def _warm_up(self) -> None:
        """First calls are slow (CUDA kernels, the voice-activity model). Pay that at start-up."""
        rng = np.random.default_rng(0)
        noise = (rng.standard_normal(16000 * 2) * 0.05).astype(np.float32)
        # vad=False: with the speech filter on, noise would be thrown away
        # before it reached the model and nothing would be warmed up.
        self._run(noise, vad=False)
        self._run(noise, prompt=COMMAND_HINT, beam=3, vad=False)
        self._run(noise)

    def _run(self, audio, prompt=None, beam=None, vad=True) -> str:
        # Settings chosen for word-for-word output: no carrying text between
        # windows, no temperature fallback that could paraphrase, and no
        # post-processing of the text beyond joining the segments.
        segments, _info = self.model.transcribe(
            audio,
            language="en",
            task="transcribe",
            beam_size=beam or config.STT_BEAM_SIZE,
            temperature=0.0,
            condition_on_previous_text=False,
            initial_prompt=prompt,
            vad_filter=vad,
            vad_parameters={"min_silence_duration_ms": 700, "speech_pad_ms": 400},
            without_timestamps=True,
            suppress_tokens=self._suppress,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()

    def transcribe_answer(self, audio) -> tuple[str, float]:
        start = time.perf_counter()
        with self._lock:
            text = self._run(np.ascontiguousarray(audio, dtype=np.float32))
        return text, time.perf_counter() - start

    def transcribe_command(self, audio) -> str:
        with self._lock:
            return self._run(np.ascontiguousarray(audio, dtype=np.float32), prompt=COMMAND_HINT, beam=3)
