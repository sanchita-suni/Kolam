"""Measure speech-to-text latency on this machine and pick a model.

    python app/bench_stt.py                    all downloaded models, on a ~20 s clip
    python app/bench_stt.py --wav my_voice.wav --text "what I said"

The default clip is synthetic speech (the Piper voice reading a 20-second
exam answer), so the latency numbers are real but the accuracy numbers are
kinder than a live microphone would give. Use --wav with a real recording
(16-bit WAV) to check accuracy on your own voice.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kolam import config  # noqa: E402
from kolam.audio_util import read_wav, resample, word_errors  # noqa: E402

REFERENCE = (
    "The battery is connected to the switch, and after the switch the wire splits at junction A "
    "into two branches. Lamp one is on the first branch and lamp two is on the second branch, so "
    "the two lamps are connected in parallel. If lamp one is removed, lamp two stays lit, because "
    "it still has its own complete path back to the battery through junction B."
)
TARGET_S = 3.0
CANDIDATES = (
    ("small.en", "float16"), ("medium.en", "float16"), ("distil-large-v3", "float16"),
    ("large-v3-turbo", "float16"), ("large-v3-turbo", "int8_float16"),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wav", help="a real recording to test with (16-bit WAV)")
    parser.add_argument("--text", help="what was said in --wav, for the accuracy column")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    from kolam.stt import Transcriber, model_path

    if args.wav:
        audio, reference = read_wav(args.wav), args.text
    else:
        from kolam.tts import PiperSynth
        synth = PiperSynth()
        audio, reference = resample(synth(REFERENCE), synth.rate, config.MIC_RATE) * 0.6, REFERENCE
    seconds = len(audio) / config.MIC_RATE
    print(f"Clip: {seconds:.1f} s of speech. Target: under {TARGET_S:.0f} s. {args.runs} runs each, after a warm-up.\n")
    print(f"{'model':<18}{'precision':<14}{'load':>7}{'median':>9}{'worst':>8}{'word errors':>14}  under target")
    results = []
    for name, compute in CANDIDATES:
        if not (model_path(name) / "model.bin").is_file():
            print(f"{name:<18}{compute:<14}  not downloaded (python app/setup_models.py --bench)")
            continue
        start = time.perf_counter()
        stt = Transcriber(name, compute_type=compute, log=lambda *_: None)
        load_s = time.perf_counter() - start
        if stt.device != "cuda":
            print(f"{name:<18}{compute:<14}  GPU not usable, skipped")
            continue
        stt.transcribe_answer(audio)
        times, text = [], ""
        for _ in range(args.runs):
            text, latency = stt.transcribe_answer(audio)
            times.append(latency)
        errors = word_errors(reference, text) if reference else None
        median, worst = statistics.median(times), max(times)
        err = f"{errors[0]} / {errors[1]}" if errors else "n/a"
        print(f"{name:<18}{compute:<14}{load_s:>6.1f}s{median:>8.2f}s{worst:>7.2f}s{err:>14}  {'yes' if worst < TARGET_S else 'NO'}")
        results.append((name, compute, median, worst, errors, text))
        del stt
    print()
    for name, compute, _median, _worst, _errors, text in results:
        print(f"[{name} {compute}] {text}\n")


if __name__ == "__main__":
    main()
