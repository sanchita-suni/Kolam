"""The serial path, end to end, against a fake board on a local TCP socket.

pyserial opens socket:// URLs with the same code path as a COM port, so this
exercises SerialSource's real read loop, reconnect and CAL sending. What it
cannot prove is anything about the real board or its USB driver.
"""
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from kolam.sources import SerialSource


class Recorder:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def touch(self, pad):
        with self.lock:
            self.calls.append(("T", pad))

    def release(self, pad):
        with self.lock:
            self.calls.append(("R", pad))

    def post(self, kind, **data):
        with self.lock:
            self.calls.append((kind, data.get("text", ""), data.get("reset", False)))

    def pads(self):
        with self.lock:
            return [c for c in self.calls if c[0] in "TR"]

    def statuses(self):
        with self.lock:
            return [c for c in self.calls if c[0] == "source_status"]


def wait_for(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def test_fake_board_over_socket():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    received = []

    ctl = Recorder()

    def connected(n):
        # pyserial discards whatever arrived before open() returned, so the
        # fake board must not talk until the source says it is connected.
        return wait_for(lambda: sum("connected on" in s[1] for s in ctl.statuses()) == n)

    src = SerialSource(ctl, port=f"socket://127.0.0.1:{port}")
    src.start()
    try:
        # ---- first connection: banner, split packets, junk, RAW lines
        conn, _ = server.accept()
        assert connected(1)
        conn.sendall(b"# KOLAM pads v1 sensor=MPR121\r\n# CAL baseline 550,551\r\n# CAL OK\r\n")
        conn.sendall(b"T,5\r\nR,")           # an event split across two packets
        time.sleep(0.05)
        conn.sendall(b"5\r\nV,1,2,3\r\nxx\xff\xfe\r\nT,9\r\nT,2\r\n")
        assert wait_for(lambda: ctl.pads() == [("T", 5), ("R", 5), ("T", 9), ("T", 2)])
        assert any(s[1] == "Board calibrated" for s in ctl.statuses())

        # ---- the app can send CAL to the board
        assert src.send("CAL") is True
        conn.settimeout(2)
        received.append(conn.recv(16))
        assert received[0] == b"CAL\n"

        # ---- the cable is pulled while pads 9 and 2 are held
        conn.close()
        assert wait_for(lambda: ctl.pads()[-2:] == [("R", 2), ("R", 9)]), ctl.pads()
        assert any(s[2] for s in ctl.statuses()), "a disconnect must tell the controller to reset"

        # ---- it reconnects by itself and carries on
        conn, _ = server.accept()
        assert connected(2)
        conn.sendall(b"# CAL OK\nT,1\nR,1\n")
        assert wait_for(lambda: ctl.pads()[-2:] == [("T", 1), ("R", 1)])
        conn.close()
    finally:
        src.shutdown()
        server.close()
