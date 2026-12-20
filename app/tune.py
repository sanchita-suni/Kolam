"""Threshold tuning helper for the pad firmware (uses the firmware's RAW mode).

    python app/tune.py                 find the board automatically
    python app/tune.py --port COM5

1. Keep your hands OFF the plate for the first 5 seconds (noise is measured).
2. Then press each pad firmly, one at a time, through the plate, a few times.
3. Press Ctrl+C. Suggested TOUCH_THRESHOLD / RELEASE_THRESHOLD lines are
   printed, ready to paste into firmware/kolam_pads/kolam_pads.ino.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

QUIET_S = 5.0


def parse_raw(line: str):
    """'V,<9 raw>,<9 delta>' -> (raw list, delta list), else None."""
    parts = line.strip().split(",")
    if len(parts) != 19 or parts[0] != "V":
        return None
    try:
        values = [int(p) for p in parts[1:]]
    except ValueError:
        return None
    return values[:9], values[9:]


def suggest(noise: list, peak: list):
    """Per pad: touch threshold halfway between noise and a firm touch, release at half of that.
    Returns (touch list, release list, warnings)."""
    touch, release, warnings = [], [], []
    for pad in range(9):
        n, p = noise[pad], peak[pad]
        if p <= 0:
            warnings.append(f"pad {pad + 1}: never touched during tuning, kept a default")
            t = max(6, 3 * n + 2)
        else:
            t = max(n + 2, round((n + p) / 2))
            if p < 3 * max(n, 1) + 2:
                warnings.append(f"pad {pad + 1}: weak signal (touch {p}, noise {n}); expect misses or false touches")
        touch.append(int(t))
        release.append(int(max(1, min(t - 1, max(t // 2, n + 1)))))
    return touch, release, warnings


def bar(value: int, scale: int, width: int = 24) -> str:
    filled = max(0, min(width, int(round(value * width / max(scale, 1)))))
    return "#" * filled + "." * (width - filled)


def main() -> int:
    import serial
    from kolam.sources import describe_ports, find_port

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port")
    args = parser.parse_args()
    port = args.port or find_port()
    if port is None:
        print("Board not found. Ports:", describe_ports(), "\nPass --port COMx.")
        return 2
    conn = serial.Serial(port, 115200, timeout=0.2)
    print(f"Connected to {port}. Waiting for the board to calibrate. HANDS OFF the plate...")
    time.sleep(2.5)
    conn.reset_input_buffer()
    conn.write(b"CAL\n")
    time.sleep(1.5)
    conn.write(b"RAW\n")
    noise, peak, touched = [0] * 9, [0] * 9, set()
    start, last_draw, buffer, got_data = time.monotonic(), 0.0, b"", False
    raw, delta = [0] * 9, [0] * 9
    try:
        while True:
            buffer += conn.read(256)
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                text = line.decode("ascii", errors="replace").strip()
                parsed = parse_raw(text)
                if parsed:
                    got_data = True
                    raw, delta = parsed
                    quiet = time.monotonic() - start < QUIET_S
                    for pad in range(9):
                        if quiet:
                            noise[pad] = max(noise[pad], abs(delta[pad]))
                        else:
                            peak[pad] = max(peak[pad], delta[pad])
                elif len(text) == 3 and text[0] in "TR" and text[1] == ",":
                    (touched.add if text[0] == "T" else touched.discard)(int(text[2]))
                elif text.startswith("#"):
                    print("\n" + text)
            now = time.monotonic()
            if now - last_draw >= 0.15:
                last_draw = now
                quiet_left = QUIET_S - (now - start)
                if not got_data and now - start > 4:
                    print("No RAW data yet. Is the Kolam firmware on this board?")
                    start = now
                    continue
                head = (f"HANDS OFF: measuring noise, {quiet_left:.0f} s left" if quiet_left > 0
                        else "Now press each pad firmly, one at a time. Ctrl+C when done.")
                scale = max(max(peak), 20)
                rows = [head, "pad    raw  delta  noise   peak  state"]
                for pad in range(9):
                    state = "TOUCH" if (pad + 1) in touched else "     "
                    rows.append(f" {pad + 1}  {raw[pad]:>6} {delta[pad]:>6} {noise[pad]:>6} {peak[pad]:>6}  {state} {bar(delta[pad], scale)}")
                sys.stdout.write("\x1b[H\x1b[J" + "\n".join(rows) + "\n")
                sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            conn.write(b"RUN\n")
            conn.close()
        except Exception:               # noqa: BLE001
            pass
    touch, release, warnings = suggest(noise, peak)
    print("\nNoise (hands off):", noise)
    print("Peak delta (firm touch):", peak)
    print("\nPaste into firmware/kolam_pads/kolam_pads.ino:\n")
    print("const int16_t TOUCH_THRESHOLD[9]   = {" + ", ".join(map(str, touch)) + "};")
    print("const int16_t RELEASE_THRESHOLD[9] = {" + ", ".join(map(str, release)) + "};")
    for warning in warnings:
        print("WARNING:", warning)
    return 0


if __name__ == "__main__":
    sys.exit(main())
