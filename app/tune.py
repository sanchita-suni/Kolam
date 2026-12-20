"""Threshold tuning helper for the pad firmware (uses the firmware's RAW mode).

    python app/tune.py                 find the board automatically
    python app/tune.py --port COM5
    python app/tune.py --guided        pad by pad, with own delta and crosstalk
    python app/tune.py --verify        touch pads 1 to 9, pass/fail table

1. Keep your hands OFF the plate for the first 5 seconds (noise is measured).
2. Then press each pad firmly, one at a time, through the plate, a few times.
3. Press Ctrl+C. Suggested TOUCH_THRESHOLD / RELEASE_THRESHOLD lines are
   printed, ready to paste into firmware/kolam_pads/kolam_pads.ino.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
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


PLATE = Path(__file__).resolve().parent.parent / "plates" / "kolam_plate1_circuit.json"
GUIDED_OUT = Path(tempfile.gettempdir()) / "kolam_tune.json"
VERIFY_OUT = Path(tempfile.gettempdir()) / "kolam_verify.json"
PRESS_S = 4.0


def beep(freq: int = 880, ms: int = 150) -> None:
    try:
        import winsound
        winsound.Beep(freq, ms)
    except Exception:                   # noqa: BLE001
        pass


def pad_labels(path: Path = PLATE) -> dict:
    try:
        pads = json.loads(Path(path).read_text(encoding="utf-8")).get("pads", {})
        return {int(k): str(v["label"]).split(".")[0].split(",")[0] for k, v in pads.items()}
    except Exception:                   # noqa: BLE001
        return {}


def collect(conn, seconds: float):
    """Read for `seconds`. Returns (raw samples, touch events as pad numbers, comment lines)."""
    samples, touches, notes, buffer = [], [], [], b""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        buffer += conn.read(256)
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            text = line.decode("ascii", errors="replace").strip()
            parsed = parse_raw(text)
            if parsed:
                samples.append(parsed[0])
            elif len(text) == 3 and text[:2] == "T," and text[2].isdigit():
                touches.append(int(text[2]))
            elif text.startswith("#"):
                notes.append(text)
    return samples, touches, notes


def median(values: list) -> float:
    ranked = sorted(values)
    return ranked[len(ranked) // 2] if ranked else 0


def measure_press(samples: list, base: list, pad: int) -> dict:
    """One press window, against the readings just before it. `held` is the level
    another pad sat at while this one was down (what the firmware acts on);
    `peak` is its single largest sample."""
    row = {"pad": pad + 1, "direction": 1, "own": 0, "held": 0, "held_pad": 0, "peak": 0, "peak_pad": 0}
    own = [s[pad] - base[pad] for s in samples]
    if not own:
        return row
    sign = 1 if max(own) >= -min(own) else -1
    ranked = sorted(sign * v for v in own)
    own_delta = ranked[int(0.9 * (len(ranked) - 1))]
    down = [s for s in samples if sign * (s[pad] - base[pad]) >= 0.5 * own_delta]
    row.update(direction=sign, own=int(own_delta))
    for other in range(9):
        if other == pad or not down:
            continue
        deltas = [sign * (s[other] - base[other]) for s in down]
        if median(deltas) > row["held"]:
            row.update(held=int(median(deltas)), held_pad=other + 1)
        if max(deltas) > row["peak"]:
            row.update(peak=int(max(deltas)), peak_pad=other + 1)
    return row


def open_board(port):
    import serial
    conn = serial.Serial(port, 115200, timeout=0.1)
    time.sleep(2.0)
    conn.reset_input_buffer()
    return conn


def guided(port: str, out: Path = GUIDED_OUT) -> int:
    labels = pad_labels()
    conn = open_board(port)
    try:
        input("Take your hands OFF the plate, then press Enter to start. ")
        conn.write(b"CAL\n")
        _, _, notes = collect(conn, 1.5)
        conn.write(b"RAW\n")
        collect(conn, 0.5)
        print("\nHANDS OFF for 5 seconds...")
        beep(440, 300)
        quiet, _, _ = collect(conn, QUIET_S)
        if not quiet:
            print("No RAW data. Is the Kolam firmware on this board?")
            return 2
        base = [round(sum(s[i] for s in quiet) / len(quiet)) for i in range(9)]
        noise = [max(abs(s[i] - base[i]) for s in quiet) for i in range(9)]
        rows, before = [], quiet[-20:]
        for pad in range(9):
            local = [median([s[i] for s in before]) for i in range(9)]
            beep(880, 200)
            print(f"\nPress pad {pad + 1} ({labels.get(pad + 1, '?')}) now, and hold it")
            samples, _, _ = collect(conn, PRESS_S)
            beep(440, 120)
            print("   let go")
            rows.append(measure_press(samples, local, pad))
            collect(conn, 1.0)
            before = collect(conn, 1.0)[0] or before
        print("\npad  own delta  other pad held   other pad peak")
        for r in rows:
            print(f" {r['pad']}   {r['direction'] * r['own']:>9}  {r['held']:>6} (pad {r['held_pad']})  {r['peak']:>6} (pad {r['peak_pad']})")
        out.write_text(json.dumps({"calibration": notes, "base": base, "noise": noise, "pads": rows}), encoding="utf-8")
        print("\nDone. This window can be closed.")
        time.sleep(3)
    finally:
        try:
            conn.write(b"RUN\n")
            conn.close()
        except Exception:               # noqa: BLE001
            pass
    return 0


def verify(port: str, out: Path = VERIFY_OUT) -> int:
    labels = pad_labels()
    conn = open_board(port)
    try:
        input("Take your hands OFF the plate, then press Enter to start. ")
        conn.write(b"RUN\nCAL\n")
        collect(conn, 2.0)
        rows = []
        for pad in range(1, 10):
            beep(880, 200)
            print(f"\nTouch pad {pad} ({labels.get(pad, '?')}) now, then let go")
            seen, end = [], time.monotonic() + 6.0
            while time.monotonic() < end and not seen:
                seen = collect(conn, 0.2)[1]
            seen += collect(conn, 1.5)[1]
            reported = sorted(set(seen))
            ok = reported == [pad]
            print(f"   firmware reported: {reported or 'nothing'}   {'PASS' if ok else 'FAIL'}")
            beep(660 if ok else 220, 150)
            rows.append({"pad": pad, "reported": reported, "pass": ok})
        out.write_text(json.dumps(rows), encoding="utf-8")
        print("\nDone. This window can be closed.")
        time.sleep(3)
    finally:
        conn.close()
    return 0


def main() -> int:
    import serial
    from kolam.sources import describe_ports, find_port

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port")
    parser.add_argument("--guided", action="store_true", help="pad by pad: own delta and crosstalk")
    parser.add_argument("--verify", action="store_true", help="touch pads 1 to 9, pass/fail table")
    args = parser.parse_args()
    port = args.port or find_port()
    if port is None:
        print("Board not found. Ports:", describe_ports(), "\nPass --port COMx.")
        return 2
    if args.guided or args.verify:
        target = GUIDED_OUT if args.guided else VERIFY_OUT
        target.unlink(missing_ok=True)
        try:
            return guided(port) if args.guided else verify(port)
        except Exception as error:      # noqa: BLE001
            target.write_text(json.dumps({"error": repr(error)}), encoding="utf-8")
            raise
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
