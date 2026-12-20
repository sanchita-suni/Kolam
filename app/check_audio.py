"""Sound check before a session: speaks one sentence, then listens for 4 seconds
and shows what the station heard.

    python app/check_audio.py [--mic N] [--speaker N]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kolam import config  # noqa: E402
from kolam.listener import LiveMic  # noqa: E402
from kolam.stt import Transcriber  # noqa: E402
from kolam.tts import PiperSynth, SoundDeviceSink, Speaker  # noqa: E402
from kolam.vad import rms  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mic", type=int, default=config.MIC_DEVICE)
    parser.add_argument("--speaker", type=int, default=config.SPEAKER_DEVICE)
    parser.add_argument("--seconds", type=float, default=4.0)
    args = parser.parse_args()

    synth = PiperSynth()
    speaker = Speaker(synth, SoundDeviceSink(synth.rate, args.speaker))
    speaker.start()
    print("Speaking...")
    speaker.say("Kolam sound check. After the beep, say a few words.", "check")
    time.sleep(0.2)
    while speaker.is_speaking():
        time.sleep(0.05)
    speaker.beep()

    mic = LiveMic(args.mic)
    mic.start()
    blocks, end = [], time.monotonic() + args.seconds
    while time.monotonic() < end:
        item = mic.read(0.2)
        if item:
            blocks.append(item[1])
    mic.stop()
    speaker.shutdown()
    if not blocks:
        print("FAIL: the microphone delivered no audio.")
        return 1
    audio = np.concatenate(blocks)
    levels = [rms(b) for b in blocks]
    print(f"Microphone: {len(audio) / config.MIC_RATE:.1f} s, quietest block {min(levels):.4f}, "
          f"loudest block {max(levels):.4f}  (speech needs to be above {config.VAD_MIN_RMS})")
    if max(levels) < config.VAD_MIN_RMS:
        print("Nothing loud enough to be speech was heard. Check the input device and its level.")
    stt = Transcriber()
    text, latency = stt.transcribe_answer(audio)
    print(f'Heard: "{text}"   ({stt.name} on {stt.device}, {latency:.2f} s)')
    return 0


if __name__ == "__main__":
    sys.exit(main())
