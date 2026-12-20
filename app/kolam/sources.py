"""Pad input from the board over serial.

(The keyboard simulator lives in ui.py, and the scripted simulator in
dryrun.py; all three end in the same controller.touch()/release() calls.)

Protocol, one line per event at 115200 baud:
    T,<pad>   touch      R,<pad>   release      (pad = 1..9)
Lines starting with '#' are information from the firmware; 'V,...' lines are
RAW-mode values. Both are ignored here.
"""
from __future__ import annotations

import threading
import time


def parse_line(line: str):
    """Return ('T' or 'R', pad) for a valid event line, else None."""
    line = line.strip()
    if len(line) != 3 or line[1] != "," or line[0] not in "TR" or line[2] not in "123456789":
        return None
    return line[0], int(line[2])


def find_port() -> str | None:
    """Guess the board's port: the only USB serial device, if there is exactly one."""
    from serial.tools import list_ports
    ports = [p for p in list_ports.comports() if p.vid is not None]
    return ports[0].device if len(ports) == 1 else None


def describe_ports() -> str:
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    if not ports:
        return "no serial ports found"
    return "; ".join(f"{p.device} ({p.description})" for p in ports)


class SerialSource(threading.Thread):
    """Reads the board forever. If the cable is pulled it releases every pad,
    tells the controller, and keeps trying to reconnect."""

    def __init__(self, controller, port: str | None = None, baud: int = 115200):
        super().__init__(name="serial", daemon=True)
        self.controller = controller
        self.port = port
        self.baud = baud
        self._running = True
        self._serial = None
        self._lock = threading.Lock()
        self._down: set[int] = set()

    def send(self, command: str) -> bool:
        with self._lock:
            if self._serial is None:
                return False
            try:
                self._serial.write((command.strip() + "\n").encode("ascii"))
                return True
            except Exception:           # noqa: BLE001 - the read loop will notice and reconnect
                return False

    def shutdown(self) -> None:
        self._running = False

    def _status(self, text: str, reset: bool = False) -> None:
        self.controller.post("source_status", text=text, reset=reset)

    def _handle(self, line: str) -> None:
        event = parse_line(line)
        if event is None:
            if line.startswith("# ERR"):
                self._status("Board: " + line[2:].strip())
            elif line.startswith("# CAL OK"):
                self._status("Board calibrated")
            return
        kind, pad = event
        if kind == "T":
            self._down.add(pad)
            self.controller.touch(pad)
        else:
            self._down.discard(pad)
            self.controller.release(pad)

    def run(self):
        import serial

        while self._running:
            port = self.port or find_port()
            if port is None:
                self._status("No board found (" + describe_ports() + "). Retrying...")
                time.sleep(1.5)
                continue
            try:
                # Opening the port resets most boards; the firmware then calibrates.
                # serial_for_url also takes plain names such as COM5; URLs such as
                # socket://host:port let the tests stand in for a board.
                conn = serial.serial_for_url(port, self.baud, timeout=0.2)
            except Exception as exc:    # noqa: BLE001
                self._status(f"Cannot open {port}: {exc}. Retrying...")
                time.sleep(1.5)
                continue
            with self._lock:
                self._serial = conn
            self._status(f"Board connected on {port}")
            buffer = b""
            try:
                while self._running:
                    data = conn.read(256)
                    if not data:
                        continue
                    buffer += data
                    while b"\n" in buffer:
                        raw, buffer = buffer.split(b"\n", 1)
                        self._handle(raw.decode("ascii", errors="replace").strip())
                    if len(buffer) > 4096:
                        buffer = b""
            except Exception as exc:    # noqa: BLE001 - cable pulled, board reset...
                self._status(f"Board disconnected ({exc}). Reconnecting...", reset=True)
            finally:
                with self._lock:
                    self._serial = None
                try:
                    conn.close()
                except Exception:       # noqa: BLE001
                    pass
                for pad in sorted(self._down):
                    self.controller.release(pad)
                self._down.clear()
            time.sleep(1.0)
