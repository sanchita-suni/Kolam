"""The controller: one thread, one event queue.

Everything that happens (a pad touched, a key pressed, speech finished, an
utterance heard) is posted to the queue. The controller feeds the gesture
detector and the exam state machine, carries out the actions they return,
writes the audit log and keeps a snapshot for the window to draw.
"""
from __future__ import annotations

import queue
import threading
import time
import wave
from pathlib import Path

import numpy as np

from . import __version__, config, machine as m
from .audit import AuditLog, append_result, new_session_id, utc_now
from .formatter import FORMATTER_VERSION
from .gestures import GestureConfig, GestureDetector


def gesture_config() -> GestureConfig:
    return GestureConfig(config.HOLD_S, config.REST_S, config.TAP_MAX_S, config.DOUBLE_GAP_S, config.GROUP_S)


class Controller(threading.Thread):
    def __init__(self, plate, speaker, listener_factory, source_name: str,
                 sessions_dir=None, results_csv=None, info: dict | None = None,
                 time_limit_s: float | None = config.TIME_LIMIT_S):
        super().__init__(name="controller", daemon=True)
        self.plate = plate
        self.speaker = speaker
        self.speaker.on_done = lambda tag, completed: self.post("speech_finished", tag=tag, completed=completed)
        self.listener = listener_factory(self.post, self.speaker.is_speaking)
        self.source_name = source_name
        self.sessions_dir = Path(sessions_dir or config.SESSIONS_DIR)
        self.results_csv = Path(results_csv or config.RESULTS_CSV)
        self.info = dict(info or {})
        self.time_limit_s = time_limit_s
        self.events: queue.Queue = queue.Queue()
        self._running = True
        self._snap_lock = threading.Lock()
        self._snapshot: dict = {}
        self.audit: AuditLog | None = None
        self.machine: m.ExamMachine | None = None
        self.detector = GestureDetector(gesture_config())
        self.finished = threading.Event()       # set when a session is submitted
        self.result: dict | None = None
        self._talking = False                   # the talk key is held
        self._awaiting = False                  # talk finished or in progress, its text has not arrived yet
        self._queued: list = []                 # pad readouts held back while the microphone is open
        self._status = ""
        self._last_spoken = None                # (pad, label)
        self._label_tag = None                  # tag of the label being spoken right now
        self._label_until = 0.0                 # keep the pad lit at least this long
        self._last_heard = ""
        self._source_status = ""
        self._recording_n = 0

    # --------------------------------------------------------- thread-safe API
    def post(self, kind: str, **data) -> None:
        data["kind"] = kind
        data.setdefault("t", time.monotonic())
        self.events.put(data)

    def touch(self, pad: int) -> None:
        self.post("touch", pad=pad)

    def release(self, pad: int) -> None:
        self.post("release", pad=pad)

    def key(self, name: str) -> None:
        self.post("key", name=name)

    def snapshot(self) -> dict:
        with self._snap_lock:
            return dict(self._snapshot)

    def shutdown(self) -> None:
        self.post("quit")

    # -------------------------------------------------------------- lifecycle
    def run(self):
        self.listener.start()
        self._new_session()
        while self._running:
            try:
                event = self.events.get(timeout=0.02)
            except queue.Empty:
                event = None
            now = time.monotonic()
            try:
                if event is not None:
                    self._handle(event)
                for gesture in self.detector.poll(now):
                    self._on_gesture(gesture)
            except Exception as exc:            # noqa: BLE001 - log it and keep the exam running
                self._status = f"Internal error: {exc}"
                if self.audit:
                    self.audit.write("error", where="controller", message=repr(exc))
            self._update_snapshot(now)
        self.listener.shutdown()
        self.speaker.shutdown()
        if self.audit:
            self.audit.write("session_end", reason="app closed", state=self.machine.state)
            self.audit.close()

    def _new_session(self, reason: str = "") -> None:
        if self.audit is not None:
            self.audit.write("session_end", reason=reason or "new session", state=self.machine.state)
            self.audit.close()
        session_id = new_session_id()
        self.audit = AuditLog(self.sessions_dir / session_id, session_id)
        self.machine = m.ExamMachine(self.plate.question, self.plate.labels, time_limit_s=self.time_limit_s)
        self.detector.reset()
        self.finished.clear()
        self.result = None
        self._talking = self._awaiting = False
        self._queued = []
        self._status = ""
        self._last_spoken = None
        self._label_tag = None
        self._last_heard = ""
        self._recording_n = 0
        cfg = self.detector.cfg
        self.audit.write(
            "session_start",
            app_version=__version__,
            plate_file=self.plate.path, plate_sha256=self.plate.sha256, plate_title=self.plate.title,
            question=self.plate.question, labels={str(k): v for k, v in self.plate.labels.items()},
            input_source=self.source_name, formatter_version=FORMATTER_VERSION,
            time_limit_s=self.time_limit_s,
            gesture_config={"hold_s": cfg.hold_s, "rest_s": cfg.rest_s,
                            "tap_max_s": cfg.tap_max_s, "double_gap_s": cfg.double_gap_s,
                            "group_s": cfg.group_s},
            **self.info,
        )
        self._do(self.machine.start(time.monotonic()))

    # ------------------------------------------------------------ event handling
    def _handle(self, ev: dict) -> None:
        kind, t = ev["kind"], ev["t"]
        mc = self.machine
        if kind == "touch":
            self.audit.write("touch", pad=ev["pad"])
            for gesture in self.detector.touch(ev["pad"], t):
                self._on_gesture(gesture)
        elif kind == "release":
            self.audit.write("release", pad=ev["pad"])
            for gesture in self.detector.release(ev["pad"], t):
                self._on_gesture(gesture)
        elif kind == "key":
            name = ev["name"]
            if name == "talk_down":
                if not self._talking and not self._awaiting:
                    self._talking = self._awaiting = True
                    self._status = ""
                    self.audit.write("talk_start", state=mc.state)
                    self.speaker.earcon("open")         # also cuts off whatever was being said
                    self.listener.start_talk()
            elif name == "talk_up":
                if self._talking:
                    self._talking = False
                    self.audit.write("talk_end", state=mc.state)
                    self.listener.stop_talk()
                    self.speaker.earcon("close")
                    self._status = "Transcribing..."
            elif name == "new_session":
                self.speaker.stop_speaking()
                self.listener.stop_talk()
                self._new_session("restarted from keyboard")
            elif name.startswith("say:") and not self._awaiting:
                # --keys accessibility fallback: a key stands in for a spoken phrase
                self.audit.write("key", name=name, state=mc.state)
                self._last_heard = name[4:]
                self._do(mc.utterance(name[4:], t, source="key"))
        elif kind == "speech_finished":
            self.audit.write("speech_end", tag=ev["tag"], completed=ev["completed"])
            if ev["tag"] == self._label_tag:
                self._label_tag = None
            self._do(mc.speech_finished(ev["tag"], ev["completed"], t))
        elif kind == "utterance":
            if not self._awaiting:                      # e.g. a new session was started mid-talk
                self.audit.write("utterance_discarded", seconds=ev.get("seconds"))
                return
            if self._talking:                           # the listener stopped by itself (time limit)
                self._talking = False
                self.audit.write("talk_end", state=mc.state, reason=ev.get("reason"))
            self._awaiting = False
            self._status = ""
            text = " ".join(ev["text"].split())
            self._last_heard = text
            wav_name = None
            audio = ev.get("audio")
            if audio is not None and len(audio):
                self._recording_n += 1
                wav_name = f"talk_{self._recording_n:03d}.wav"
                self._save_wav(self.audit.dir / wav_name, audio)
            self.audit.write("utterance", text=text, seconds=ev.get("seconds"), stt_latency_s=ev.get("latency"),
                             skipped=ev.get("skipped", ""), wav=wav_name, state=mc.state)
            queued, self._queued = self._queued, []
            self._do(list(mc.utterance(text, t)) + queued)
        elif kind == "source_status":
            self._source_status = ev["text"]
            self.audit.write("source_status", text=ev["text"])
            if ev.get("reset"):
                self.detector.reset()           # the board went away: nothing can still be "held"
        elif kind == "error":
            self._status = f"Error in {ev['where']}: {ev['message']}"
            self.audit.write("error", where=ev["where"], message=ev["message"])
        elif kind == "quit":
            self._running = False

    def _on_gesture(self, gesture) -> None:
        self.audit.write("gesture", gesture=gesture.kind, pad=gesture.pad)
        actions = self.machine.gesture(gesture.kind, gesture.pad, gesture.t)
        if self._awaiting:
            # The microphone is open: say the label after the talk key is released.
            self._do([a for a in actions if not isinstance(a, m.Say)])
            held = [a for a in actions if isinstance(a, m.Say)]
            self._queued += held
            for say in held:
                self.audit.write("label_queued", pad=say.pad, text=say.text)
        else:
            self._do(actions)

    def _do(self, actions) -> None:
        """Carry out a batch of actions. Everything to be said in one batch is
        spoken as one piece (in order), led by the batch's earcon if it has one."""
        says, earcon = [], None
        for action in actions:
            if isinstance(action, m.Say):
                says.append(action)
            elif isinstance(action, m.Earcon):
                earcon = action.name
            elif isinstance(action, m.StopSpeech):
                self.speaker.stop_speaking()
            elif isinstance(action, m.Adjust):
                if action.what == "volume":
                    value = self.speaker.change_volume(action.direction)
                else:
                    value = self.speaker.change_speed(action.direction)
                self.audit.write("tts_adjust", what=action.what, value=value)
            elif isinstance(action, m.Log):
                self.audit.write(action.event, **action.data)
            elif isinstance(action, m.Finish):
                lines = list(action.lines)
                row = {
                    "session_id": self.audit.session_id,
                    "submitted_at_utc": utc_now(),
                    "plate": Path(self.plate.path).name,
                    "time_to_submit_s": action.elapsed_s,
                    "labels_heard": action.labels_heard,
                    "edits": action.edits,
                    "answer_sha256": action.sha256,
                    "formatter_version": FORMATTER_VERSION,
                    "answer_formatted": "\n".join(line["formatted"] for line in lines),
                    "answer_transcript": "\n".join(line["transcript"] for line in lines),
                }
                append_result(self.results_csv, row)
                self.audit.write("result_written", file=str(self.results_csv), **row)
                self.result = dict(row, lines=lines, audit_log=str(self.audit.path))
                self.finished.set()
        if says:
            self._label_tag = None
            pieces = []
            for say in says:
                data = {"speech": say.kind, "text": say.text, "tag": say.tag}
                if say.pad is not None:
                    data["pad"] = say.pad
                    self._last_spoken = (say.pad, say.text)
                    self._label_until = time.monotonic() + 0.8
                self.audit.write("speak", **data)
                pieces.append(say.text if say.text[-1:] in ".?!" else say.text + ".")
            if says[-1].pad is not None:
                self._label_tag = says[-1].tag
            text = says[0].text if len(says) == 1 else " ".join(pieces)
            self.speaker.say(text, says[-1].tag, earcon=earcon)
        elif earcon is not None:
            self.speaker.earcon(earcon)

    @staticmethod
    def _save_wav(path: Path, audio) -> None:
        pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2")
        with wave.open(str(path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(config.MIC_RATE)
            out.writeframes(pcm.tobytes())

    def _update_snapshot(self, now: float) -> None:
        mc = self.machine
        speaking_pad = None
        if self._last_spoken and (self._label_tag is not None or now < self._label_until):
            speaking_pad = self._last_spoken[0]
        elapsed = 0.0
        if mc.started_at is not None:
            elapsed = self.result["time_to_submit_s"] if self.result else now - mc.started_at
        snap = {
            "state": mc.state,
            "listening": self._talking,
            "transcribing": self._awaiting and not self._talking,
            "waiting_for": mc.waiting_for,
            "lines": [{"n": i + 1, "formatted": line.formatted, "transcript": line.transcript,
                       "ambiguous": line.ambiguous, "confirmed": line.confirmed, "fallback": line.fallback}
                      for i, line in enumerate(mc.lines)],
            "down": self.detector.down_pads(),
            "resting": self.detector.resting_pads(now),
            "spoken": self._last_spoken,
            "speaking_pad": speaking_pad,
            "speaking": self.speaker.is_speaking(),
            "status": self._status,
            "heard": self._last_heard,
            "labels_heard": mc.labels_heard,
            "edits": mc.edits,
            "elapsed": elapsed,
            "time_limit": self.time_limit_s,
            "session": self.audit.session_id,
            "source": self.source_name,
            "source_status": self._source_status,
            "mic_level": getattr(self.listener, "level", 0.0),
            "mic_speech": getattr(self.listener, "in_speech", False),
            "result": self.result,
            "labels": self.plate.labels,
            "title": self.plate.title,
        }
        with self._snap_lock:
            self._snapshot = snap
