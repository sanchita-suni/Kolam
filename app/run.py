"""Kolam exam station.

    python app/run.py                       keyboard simulator (keys 1-9 are the pads)
    python app/run.py --source serial       pads from the board (port found automatically)
    python app/run.py --source serial --port COM5

The student uses the pads and one talk key: hold Space to talk, release to stop.

Author: Sanchita Sunil
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> int:
    from kolam import config

    parser = argparse.ArgumentParser(description="Kolam tactile exam station")
    parser.add_argument("--plate", default=str(config.DEFAULT_PLATE), help="plate JSON file")
    parser.add_argument("--source", choices=("sim", "serial"), default="sim",
                        help="pad input: keyboard simulator (default) or the board")
    parser.add_argument("--port", help="serial port of the board, e.g. COM5 (default: find it)")
    parser.add_argument("--stt-model", help=f"Whisper model (default {config.STT_MODEL})")
    parser.add_argument("--voice", help=f"Piper voice (default {config.TTS_VOICE})")
    parser.add_argument("--mic", type=int, default=config.MIC_DEVICE, help="input device number")
    parser.add_argument("--speaker", type=int, default=config.SPEAKER_DEVICE, help="output device number")
    parser.add_argument("--list-devices", action="store_true", help="list sound devices and serial ports")
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--keys", action="store_true",
                        help="accessibility fallback: single keys stand in for the spoken commands")
    parser.add_argument("--time-limit", type=float, metavar="MINUTES",
                        help="exam time limit; the student hears the time left when they say 'time'")
    args = parser.parse_args()

    if args.list_devices:
        import sounddevice as sd
        from kolam.sources import describe_ports
        print(sd.query_devices())
        print("\nSerial ports:", describe_ports())
        return 0

    from kolam.plate import PlateError, load_plate
    try:
        plate = load_plate(args.plate)
    except PlateError as exc:
        print(f"Cannot start: {exc}")
        print("Put the plate file there, or pass another one with --plate <file>.")
        return 2
    print(f"Plate: {plate.title}  ({plate.path})")

    from kolam.listener import LiveMic
    from kolam.station import build
    from kolam.tts import SoundDeviceSink
    from kolam.ui import Window

    try:
        controller, _speaker, _stt = build(
            plate, LiveMic(args.mic),
            lambda rate: SoundDeviceSink(rate, args.speaker),
            source_name=args.source, stt_model=args.stt_model, voice=args.voice,
            time_limit_s=args.time_limit * 60 if args.time_limit else config.TIME_LIMIT_S,
        )
    except FileNotFoundError as exc:
        print(f"Cannot start: {exc}")
        return 2

    serial_source = None
    if args.source == "serial":
        from kolam.sources import SerialSource
        serial_source = SerialSource(controller, args.port)

    window = Window(controller, simulate_keys=(args.source == "sim"),
                    serial_source=serial_source, fullscreen=args.fullscreen, command_keys=args.keys)
    controller.start()
    if serial_source is not None:
        serial_source.start()
    print("Ready.")
    window.run()
    controller.join(timeout=3)
    return 0


if __name__ == "__main__":
    sys.exit(main())
