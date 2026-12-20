"""Large-text window for the camera, and the keyboard pad simulator.

Keys
  1-9      pads (hold the key = hold the pad). The number pad has the same
           layout as the plate: 7 8 9 on top, 1 2 3 at the bottom.
  Space    start answering / finish the recording
  S A C Q  submit / start again / change the last sentence / repeat the question
           (keyboard stand-ins for the voice commands)
  F2       new session        F5   recalibrate the board (serial only)
  F11      full screen        Esc  quit
"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

from . import machine as m

BG = "#0d1117"
PANEL = "#161b22"
TEXT = "#f0f6fc"
DIM = "#8b949e"
IDLE = "#21262d"
TOUCH = "#1f6feb"
REST = "#484f58"
SPOKEN = "#f2cc60"
ACTIVE_STATE = "#2ea043"
RECORD = "#da3633"

KEY_COMMANDS = {
    "s": m.CMD_SUBMIT, "a": m.CMD_START_AGAIN, "c": m.CMD_CHANGE_LAST, "q": m.CMD_REPEAT,
}
GRID_ROWS = ((7, 8, 9), (4, 5, 6), (1, 2, 3))     # pad 1 is bottom-left


def key_to_pad(event) -> int | None:
    sym = event.keysym
    if sym.startswith("KP_"):
        sym = sym[3:]
    if len(sym) == 1 and sym in "123456789":
        return int(sym)
    if event.char and event.char in "123456789":
        return int(event.char)
    return None


class Window:
    def __init__(self, controller, simulate_keys: bool = True, serial_source=None, fullscreen: bool = False):
        self.controller = controller
        self.simulate_keys = simulate_keys
        self.serial_source = serial_source
        self._keys_down: set[int] = set()
        self._last_size = (0, 0)

        try:                            # sharp text on scaled displays
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:               # noqa: BLE001 - not Windows, or already set
            pass
        self.root = root = tk.Tk()
        root.title("Kolam")
        root.configure(bg=BG)
        self.dpi = max(1.0, root.winfo_fpixels("1i") / 96.0)
        root.geometry(f"{int(1280 * self.dpi)}x{int(720 * self.dpi)}")
        root.minsize(int(900 * self.dpi), int(520 * self.dpi))
        if fullscreen:
            root.attributes("-fullscreen", True)

        self.f_title = tkfont.Font(family="Segoe UI", size=-27, weight="bold")
        self.f_state = tkfont.Font(family="Segoe UI", size=-24, weight="bold")
        self.f_pad = tkfont.Font(family="Segoe UI", size=-53, weight="bold")
        self.f_label = tkfont.Font(family="Segoe UI", size=-35, weight="bold")
        self.f_text = tkfont.Font(family="Segoe UI", size=-35)
        self.f_small = tkfont.Font(family="Segoe UI", size=-17)
        self.f_head = tkfont.Font(family="Segoe UI", size=-19, weight="bold")

        root.columnconfigure(0, weight=5, uniform="col")
        root.columnconfigure(1, weight=6, uniform="col")
        root.rowconfigure(2, weight=1)

        # ---- header
        header = tk.Frame(root, bg=BG)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", padx=24, pady=(16, 4))
        self.title = tk.Label(header, text="KOLAM", font=self.f_title, fg=TEXT, bg=BG, anchor="w")
        self.title.pack(side="left")
        self.stats = tk.Label(header, text="", font=self.f_head, fg=DIM, bg=BG, anchor="e")
        self.stats.pack(side="right")

        # ---- state strip
        strip = tk.Frame(root, bg=BG)
        strip.grid(row=1, column=0, columnspan=2, sticky="ew", padx=24, pady=8)
        self.state_labels = {}
        for n, state in enumerate(m.STATES):
            strip.columnconfigure(n, weight=1, uniform="state")
            label = tk.Label(strip, text=state.upper(), font=self.f_state, fg=DIM, bg=IDLE, pady=10)
            label.grid(row=0, column=n, sticky="ew", padx=4)
            self.state_labels[state] = label

        # ---- left: the pad grid and the label last spoken
        left = tk.Frame(root, bg=BG)
        left.grid(row=2, column=0, sticky="nsew", padx=(24, 12), pady=8)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)
        grid = tk.Frame(left, bg=BG)
        grid.grid(row=0, column=0, sticky="nsew")
        self.cells = {}
        for r, row in enumerate(GRID_ROWS):
            grid.rowconfigure(r, weight=1, uniform="cell")
            for c, pad in enumerate(row):
                grid.columnconfigure(c, weight=1, uniform="cell")
                cell = tk.Label(grid, text=str(pad), font=self.f_pad, fg=DIM, bg=IDLE)
                cell.grid(row=r, column=c, sticky="nsew", padx=5, pady=5)
                self.cells[pad] = cell
        self.spoken = tk.Label(left, text="", font=self.f_label, fg=SPOKEN, bg=BG,
                               justify="left", anchor="w", wraplength=500, height=3)
        self.spoken.grid(row=1, column=0, sticky="ew", pady=(10, 0))

        # ---- right: the transcript
        right = tk.Frame(root, bg=PANEL)
        right.grid(row=2, column=1, sticky="nsew", padx=(12, 24), pady=8)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        self.t_head = tk.Label(right, text="TRANSCRIPT", font=self.f_head, fg=DIM, bg=PANEL, anchor="w")
        self.t_head.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 4))
        self.transcript = tk.Label(right, text="", font=self.f_text, fg=TEXT, bg=PANEL,
                                   justify="left", anchor="nw", wraplength=600)
        self.transcript.grid(row=1, column=0, sticky="nsew", padx=20, pady=(4, 16))

        # ---- footer
        footer = tk.Frame(root, bg=BG)
        footer.grid(row=3, column=0, columnspan=2, sticky="ew", padx=24, pady=(4, 14))
        self.status = tk.Label(footer, text="", font=self.f_head, fg=TEXT, bg=BG, anchor="w")
        self.status.pack(side="top", fill="x")
        self.hint = tk.Label(footer, text="", font=self.f_small, fg=DIM, bg=BG, anchor="w")
        self.hint.pack(side="top", fill="x")

        root.bind("<KeyPress>", self._key_press)
        root.bind("<KeyRelease>", self._key_release)
        root.bind("<FocusOut>", self._focus_out)
        root.bind("<Configure>", self._resize)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(50, self._tick)
        root.focus_force()

    # ------------------------------------------------------------------ keys
    def _key_press(self, event):
        pad = key_to_pad(event)
        if pad is not None:
            if self.simulate_keys and pad not in self._keys_down:   # ignore auto-repeat
                self._keys_down.add(pad)
                self.controller.touch(pad)
            return
        sym = event.keysym
        if sym == "space":
            self.controller.key("space")
        elif sym.lower() in KEY_COMMANDS:
            self.controller.key("cmd:" + KEY_COMMANDS[sym.lower()])
        elif sym == "F2":
            self.controller.key("new_session")
        elif sym == "F5" and self.serial_source is not None:
            self.serial_source.send("CAL")
        elif sym == "F11":
            self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))
        elif sym == "Escape":
            self.close()

    def _key_release(self, event):
        pad = key_to_pad(event)
        if pad is not None and pad in self._keys_down:
            self._keys_down.discard(pad)
            self.controller.release(pad)

    def _focus_out(self, event):
        if event.widget is self.root:
            for pad in sorted(self._keys_down):     # a key-up we will never see
                self.controller.release(pad)
            self._keys_down.clear()

    # ---------------------------------------------------------------- layout
    def _resize(self, event):
        if event.widget is not self.root:
            return
        size = (event.width, event.height)
        if size == self._last_size:
            return
        self._last_size = size
        scale = max(0.5, min(event.width / 1280, event.height / 720))
        self.f_title.configure(size=-int(28 * scale))       # negative = pixels
        self.f_state.configure(size=-int(24 * scale))
        self.f_pad.configure(size=-int(54 * scale))
        self.f_label.configure(size=-int(32 * scale))
        self.f_text.configure(size=-int(36 * scale))
        self.f_small.configure(size=-max(11, int(16 * scale)))
        self.f_head.configure(size=-max(12, int(19 * scale)))
        self.spoken.configure(wraplength=int(event.width * 5 / 11) - 60)
        self.transcript.configure(wraplength=int(event.width * 6 / 11) - 90)

    # ------------------------------------------------------------------ draw
    def _tick(self):
        snap = self.controller.snapshot()
        if snap:
            self._draw(snap)
        self.root.after(50, self._tick)

    def _draw(self, s: dict):
        state = s["state"]
        for name, label in self.state_labels.items():
            if name == state:
                colour = RECORD if (state == m.ANSWERING and s["phase"] == "recording") else ACTIVE_STATE
                label.configure(bg=colour, fg="#ffffff")
            else:
                label.configure(bg=IDLE, fg=DIM)

        highlight = s["speaking_pad"]
        for pad, cell in self.cells.items():
            if pad == highlight:
                cell.configure(bg=SPOKEN, fg="#000000")
            elif pad in s["resting"]:
                cell.configure(bg=REST, fg=TEXT)
            elif pad in s["down"]:
                cell.configure(bg=TOUCH, fg="#ffffff")
            else:
                cell.configure(bg=IDLE, fg=DIM)
        if s["spoken"]:
            self.spoken.configure(text=f"Pad {s['spoken'][0]}:  {s['spoken'][1]}",
                                  fg=SPOKEN if highlight else DIM)
        else:
            self.spoken.configure(text="")

        if state == m.ANSWERING:
            head = "LIVE TRANSCRIPT" if s["mode"] == m.MODE_FULL else "NEW LAST SENTENCE (LIVE)"
        elif state == m.SUBMITTED:
            head = "SUBMITTED ANSWER"
        elif state == m.REVIEW:
            head = "YOUR ANSWER, WORD FOR WORD"
        else:
            head = "TRANSCRIPT"
        self.t_head.configure(text=head)
        text = s["transcript"]
        if state == m.ANSWERING and not text:
            text = {"prompt": "", "recording": "Listening...", "transcribing": "Transcribing..."}.get(s["phase"], "")
        self.transcript.configure(text=text, fg=TEXT if s["transcript"] else DIM)

        minutes, seconds = divmod(int(s["elapsed"]), 60)
        self.stats.configure(
            text=f"{minutes:02d}:{seconds:02d}    labels heard {s['labels_heard']}    edits {s['edits']}"
        )
        mic = "●" if s["mic_speech"] else "○"
        parts = [s["status"] or self._default_status(s)]
        if s["source_status"]:
            parts.append(s["source_status"])
        self.status.configure(text="     ".join(p for p in parts if p))
        heard = f'   heard: "{s["heard"]}"' if s["heard"] else ""
        source = "keys 1-9 = pads" if self.simulate_keys else "pads: board"
        self.hint.configure(
            text=f"mic {mic}{heard}    {source}   Space answer/finish   S submit   A start again   "
                 f"C change last   Q repeat   F2 new   Esc quit"
        )

    @staticmethod
    def _default_status(s: dict) -> str:
        state = s["state"]
        if state == m.QUESTION:
            return "Reading the question"
        if state == m.EXPLORING:
            return 'Double tap or hold a pad to hear it. Say "answer" when ready.'
        if state == m.ANSWERING:
            return "Get ready..." if s["phase"] == "prompt" else ""
        if state == m.REVIEW:
            return 'Say "submit", "start again", "change the last sentence" or "repeat the question".'
        if state == m.SUBMITTED:
            digest = s["result"]["answer_sha256"] if s["result"] else ""
            return f"Submitted and logged.  SHA-256 {digest}"
        return ""

    # ------------------------------------------------------------------- run
    def close(self):
        self.controller.shutdown()
        self.root.after(150, self.root.destroy)

    def run(self):
        self.root.mainloop()
