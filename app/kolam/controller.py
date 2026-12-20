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
from .commands import normalise, parse_command
from .gestures import GestureConfig, GestureDetector

# Things Whisper tends to "hear" in pure noise. Never worth a spoken reply.
NOISE_PHRASES = {"", "you", "thank you", "thanks", "thanks for watching", "bye", "okay", "ok", "so", "oh", "hmm", "uh", "um"}
NAG_INTERVAL_S = 6.0


def gesture_config() -> GestureConfig:
    return GestureConfig(config.HOLD_S, config.REST_S, config.TAP_MAX_S, config.DOUBLE_GAP_S, config.GROUP_S)


class Controller(threading.Thread):
    def __init__(self, plate, speaker, listener_factory, source_name: str,
                 sessions_dir=None, results_csv=None, info: dict | None = None):
        super().__init__(name="controller", daemon=True)
        self.plate = plate
        self.speaker = speaker
        self.speaker.on_done = lambda tag, completed: self.post("speech_finished", tag=tag, completed=completed)
        self.listener = listener_factory(self.post, self.speaker.is_speaking)
        self.source_name = source_name
        self.sessions_dir = Path(sessions_dir or config.SESSIONS_DIR)
        self.results_csv = Path(results_csv or config.RESULTS_CSV)
        self.info = dict(info or {})
        self.events: queue.Queue = queue.Queue()
        self._running = True
        self._snap_lock = threading.Lock()
        self._snapshot: dict = {}
        self.audit: AuditLog | None = None
        self.machine: m.ExamMachine | None = None
        self.detector = GestureDetector(gesture_config())
        self.finished = threading.Event()       # set when a session is submitted
        self.result: dict | None = None
        self._live = ""
        self._status = ""
        self._last_spoken = None                # (pad, label)
        self._label_tag = None                  # tag of the label being spoken right now
        self._label_until = 0.0                 # keep the pad lit at least this long
        self._last_heard = ""
        self._source_status = ""
        self._last_nag = 0.0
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
        self.machine = m.ExamMachine(self.plate.question, self.plate.labels)
        self.detector.reset()
        self.finished.clear()
        self.result = None
        self._live = ""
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
            input_source=self.source_name,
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
            if name == "space":
                self.audit.write("key", name="space", state=mc.state)
                self._do(mc.space(t))
            elif name == "new_session":
                self.speaker.stop_speaking()
                self.listener.stop_answer()
                self._new_session("restarted from keyboard")
            elif name.startswith("cmd:"):
                self.audit.write("key", name=name, state=mc.state)
                self._do(mc.command(name[4:], t, source="key"))
        elif kind == "speech_finished":
            self.audit.write("speech_end", tag=ev["tag"], completed=ev["completed"])
            if ev["tag"] == self._label_tag:
                self._label_tag = None
            self._do(mc.speech_finished(ev["tag"], ev["completed"], t))
        elif kind == "utterance":
            text = ev["text"]
            command = parse_command(text)
            self._last_heard = text
            self.audit.write("utterance", text=text, seconds=ev.get("seconds"), command=command, state=mc.state)
            if command:
                self._do(mc.command(command, t))
            elif normalise(text) not in NOISE_PHRASES and t - self._last_nag >= NAG_INTERVAL_S:
                actions = mc.unrecognised(text, t)
                if actions:
                    self._last_nag = t
                self._do(actions)
        elif kind == "recording_started":
            self._live = ""
            self._status = "Recording. It ends after 3 seconds of silence, or press Space."
            self.audit.write("recording_started", mode=ev["mode"])
        elif kind == "partial":
            if mc.state == m.ANSWERING:
                self._live = ev["text"]
        elif kind == "recording_ended":
            self._status = "Transcribing..." if mc.state == m.ANSWERING else ""
            self.audit.write("recording_ended", reason=ev["reason"], seconds=ev["seconds"])
            self._do(mc.recording_ended(t))
        elif kind == "recording_done":
            if mc.state != m.ANSWERING:         # e.g. a new session was started mid-recording
                self.audit.write("recording_discarded", seconds=ev["seconds"], state=mc.state)
                self._status = ""
                return
            self._recording_n += 1
            wav_name = f"recording_{self._recording_n:02d}.wav"
            self._save_wav(self.audit.dir / wav_name, ev["audio"])
            self.audit.write("recording_transcribed", text=ev["text"], seconds=ev["seconds"],
                             stt_latency_s=ev["latency"], mode=ev["mode"], wav=wav_name)
            self._status = ""
            self._live = ""
            self._do(mc.recording_done(ev["text"], t))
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
        self._do(self.machine.gesture(gesture.kind, gesture.pad, gesture.t))

    def _do(self, actions) -> None:
        for action in actions:
            if isinstance(action, m.Say):
                data = {"speech": action.kind, "text": action.text, "tag": action.tag}
                self._label_tag = None
                if action.pad is not None:
                    data["pad"] = action.pad
                    self._last_spoken = (action.pad, action.text)
                    self._label_tag = action.tag
                    self._label_until = time.monotonic() + 0.8
                self.audit.write("speak", **data)
                self.speaker.say(action.text, action.tag)
            elif isinstance(action, m.Beep):
                self.speaker.beep()
            elif isinstance(action, m.StartRecording):
                self.listener.start_answer(action.mode)
            elif isinstance(action, m.StopRecording):
                self._status = "Transcribing..."
                self.listener.stop_answer()
            elif isinstance(action, m.Log):
                self.audit.write(action.event, **action.data)
            elif isinstance(action, m.Finish):
                row = {
                    "session_id": self.audit.session_id,
                    "submitted_at_utc": utc_now(),
                    "plate": Path(self.plate.path).name,
                    "time_to_submit_s": action.elapsed_s,
                    "labels_heard": action.labels_heard,
                    "edits": action.edits,
                    "answer_sha256": action.sha256,
                }
                append_result(self.results_csv, row)
                self.audit.write("result_written", file=str(self.results_csv), **row)
                self.result = dict(row, final_answer=action.final_answer, audit_log=str(self.audit.path))
                self.finished.set()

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
        transcript = self._live if mc.state == m.ANSWERING and self._live else mc.transcript
        speaking_pad = None
        if self._last_spoken and (self._label_tag is not None or now < self._label_until):
            speaking_pad = self._last_spoken[0]
        elapsed = 0.0
        if mc.started_at is not None:
            elapsed = self.result["time_to_submit_s"] if self.result else now - mc.started_at
        snap = {
            "state": mc.state,
            "phase": mc.phase,
            "mode": mc.mode,
            "down": self.detector.down_pads(),
            "resting": self.detector.resting_pads(now),
            "spoken": self._last_spoken,
            "speaking_pad": speaking_pad,
            "speaking": self.speaker.is_speaking(),
            "transcript": transcript,
            "live": mc.state == m.ANSWERING,
            "status": self._status,
            "heard": self._last_heard,
            "labels_heard": mc.labels_heard,
            "edits": mc.edits,
            "elapsed": elapsed,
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
