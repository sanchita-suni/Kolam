"""Scripted dry run of the whole exam, with no hardware and no human.

A scripted simulator presses and releases pads through the same calls the
keyboard simulator uses. A scripted microphone plays synthetic speech (the
"student") into the same listener the real microphone feeds. Everything in
between is the real thing: gesture detector, state machine, Piper speech,
Whisper on the GPU, audit log and results.csv. It runs in real time
(about two and a half minutes) and plays no sound.

    python app/dryrun.py            exits 0 only if every check passes

Output goes to ./dryrun_output so real sessions and results.csv stay clean.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kolam import config, machine as m  # noqa: E402
from kolam.audio_util import resample  # noqa: E402
from kolam.listener import ScriptedMic  # noqa: E402
from kolam.plate import load_plate  # noqa: E402
from kolam.station import build  # noqa: E402
from kolam.tts import NullSink, PiperSynth  # noqa: E402

SAMPLE_PLATE = config.ROOT / "tests" / "fixtures" / "sample_plate.json"
OUT = config.ROOT / "dryrun_output"

ANSWER_1 = "The lamps are connected in series."
ANSWER_2 = "The two lamps are connected in parallel. If lamp one is removed, lamp two also goes out."
NEW_LAST = "If lamp one is removed, lamp two stays lit."
EXPECTED_FINAL = "The two lamps are connected in parallel. If lamp one is removed, lamp two stays lit."


def words(text: str) -> list[str]:
    """Words only: lower case, punctuation dropped."""
    import re
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()


class DryRun:
    def __init__(self, plate, student_voice: str | None, stt_model: str | None = None):
        self.plate = plate
        self.mic = ScriptedMic()
        self.checks: list[tuple[bool, str]] = []
        self.presses = 0
        self.releases = 0
        self.t0 = time.monotonic()
        self.controller, self.speaker, self.stt = build(
            plate, self.mic, lambda rate: NullSink(rate, realtime=True), source_name="scripted-simulator",
            sessions_dir=OUT / "sessions", results_csv=OUT / "results.csv", log=self.say, stt_model=stt_model,
        )
        self.student = PiperSynth(student_voice) if student_voice else self.speaker.synth
        self._speech: dict[str, object] = {}

    # ------------------------------------------------------------- helpers
    def say(self, text: str) -> None:
        print(f"[{time.monotonic() - self.t0:7.2f}] {text}", flush=True)

    def check(self, ok: bool, what: str) -> None:
        self.checks.append((bool(ok), what))
        self.say(("  PASS  " if ok else "  FAIL  ") + what)

    def snap(self) -> dict:
        return self.controller.snapshot()

    def wait(self, condition, timeout: float, what: str) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            snap = self.snap()
            if snap and condition(snap):
                return True
            time.sleep(0.02)
        self.say(f"  (timed out after {timeout:.0f} s waiting for {what})")
        return False

    def wait_state(self, state: str, phase: str | None = None, timeout: float = 30.0) -> bool:
        return self.wait(lambda s: s["state"] == state and (phase is None or s["phase"] == phase),
                         timeout, f"{state} {phase or ''}")

    def wait_quiet(self, timeout: float = 40.0) -> None:
        """Until the station has stopped talking and is listening again."""
        self.wait(lambda s: not s["speaking"], timeout, "speech to end")
        time.sleep(config.MUTE_TAIL_S + 0.3)

    def press(self, pad: int) -> None:
        self.presses += 1
        self.controller.touch(pad)

    def release(self, pad: int) -> None:
        self.releases += 1
        self.controller.release(pad)

    def tap(self, pad: int, seconds: float = 0.09) -> None:
        self.press(pad)
        time.sleep(seconds)
        self.release(pad)

    def double_tap(self, pad: int) -> None:
        self.tap(pad)
        time.sleep(0.12)
        self.tap(pad)

    def hold(self, pad: int, seconds: float) -> None:
        self.press(pad)
        time.sleep(seconds)
        self.release(pad)

    def student_says(self, text: str, wait: bool = True) -> None:
        if text not in self._speech:
            self._speech[text] = resample(self.student(text), self.student.rate, config.MIC_RATE) * 0.5
        self.say(f'student says: "{text}"')
        seconds = self.mic.say(self._speech[text])
        if wait:
            time.sleep(seconds)

    def labels_heard(self) -> int:
        return self.snap()["labels_heard"]

    def spoken_pad(self):
        spoken = self.snap()["spoken"]
        return spoken[0] if spoken else None

    # -------------------------------------------------------------- script
    def run(self) -> None:
        self.t0 = time.monotonic()
        self.controller.start()

        self.say("STEP 1  the question is spoken")
        self.check(self.wait_state(m.QUESTION, timeout=5), "state is Question while the question is read")
        time.sleep(2.0)
        self.check(self.snap()["speaking"], "the station is speaking the question")

        self.say("STEP 2  double tap pad 5 while the question is still playing")
        self.double_tap(5)
        self.check(self.wait(lambda s: s["spoken"] and s["spoken"][0] == 5, 2, "label 5"),
                   "double tap spoke the label of pad 5")
        self.check(self.snap()["state"] == m.EXPLORING, "state moved to Exploring")
        self.check(self.snap()["spoken"][1] == self.plate.labels[5], "the words spoken are the plate's label for pad 5")
        self.wait_quiet()

        self.say("STEP 3  hold pad 9 for one second")
        before = self.labels_heard()
        self.press(9)
        time.sleep(0.5)
        self.check(self.labels_heard() == before, "nothing is spoken after only 0.5 s")
        time.sleep(0.5)
        self.release(9)
        self.check(self.spoken_pad() == 9 and self.labels_heard() == before + 1, "hold spoke the label of pad 9, once")

        self.say("STEP 4  a new gesture interrupts speech: double tap pad 6 while label 9 is playing")
        self.check(self.snap()["speaking"], "label 9 is still being spoken")
        self.double_tap(6)
        self.check(self.wait(lambda s: s["spoken"] and s["spoken"][0] == 6, 2, "label 6"), "label 6 took over")
        self.wait_quiet()

        self.say("STEP 5  resting hand on pads 7 and 8 for more than 3 s, then hold pad 2")
        before = self.labels_heard()
        self.press(7)
        time.sleep(0.03)
        self.press(8)
        time.sleep(3.3)
        self.check(self.labels_heard() == before, "the resting hand itself spoke nothing")
        self.check(self.snap()["resting"] == [7, 8], "pads 7 and 8 are marked as resting")
        self.hold(2, 1.0)
        self.check(self.spoken_pad() == 2 and self.labels_heard() == before + 1,
                   "hold on pad 2 spoke its label although the hand is resting")
        self.release(7)
        self.release(8)
        self.wait_quiet()

        self.say("STEP 6  noise: sliding over pads, two-finger taps, a single tap, a short press")
        before = self.labels_heard()
        for pad in (1, 2, 3, 6, 5, 4, 7, 8, 9):         # slide, fingers overlapping
            self.press(pad)
            time.sleep(0.12)
            self.release(pad)
        time.sleep(0.5)
        for _ in range(2):                              # two fingers tapping together, twice
            self.press(4)
            self.press(5)
            time.sleep(0.08)
            self.release(4)
            self.release(5)
            time.sleep(0.1)
        time.sleep(0.5)
        self.tap(1)                                     # one tap
        time.sleep(0.6)
        self.hold(3, 0.45)                              # too short for a hold, too long for a tap
        time.sleep(1.0)
        self.check(self.labels_heard() == before, "none of that spoke anything")

        self.say('STEP 7  voice command "answer", then a first answer ended by silence')
        self.student_says("Answer.")
        self.check(self.wait_state(m.ANSWERING, "recording", 15), "saying answer started the recording")
        time.sleep(0.4)
        self.hold(1, 1.0)                               # touching while recording must stay silent
        self.student_says(ANSWER_1)
        self.check(self.wait_state(m.REVIEW, timeout=20), "silence ended the recording and the state is Review")
        first = self.snap()["transcript"]
        self.say(f'  transcript v1: "{first}"')
        self.check(words(first) == words(ANSWER_1), "transcript v1 matches what was said, word for word")
        self.check(self.snap()["speaking"], "the answer is being read back")
        self.wait_quiet()

        self.say('STEP 8  voice command "start again", second answer ended with Space')
        self.student_says("Start again.")
        self.check(self.wait_state(m.ANSWERING, "recording", 15), "start again opened a new recording")
        time.sleep(0.4)
        self.student_says(ANSWER_2)
        time.sleep(0.5)
        self.controller.key("space")
        self.check(self.wait_state(m.REVIEW, timeout=20), "Space ended the recording")
        second = self.snap()["transcript"]
        self.say(f'  transcript v2: "{second}"')
        self.check(words(second) == words(ANSWER_2), "transcript v2 matches what was said, word for word")
        self.wait_quiet()

        self.say('STEP 9  voice command "change the last sentence"')
        self.student_says("Change the last sentence.")
        self.check(self.wait_state(m.ANSWERING, "recording", 15), "change the last sentence opened a recording")
        time.sleep(0.4)
        self.student_says(NEW_LAST)
        self.check(self.wait_state(m.REVIEW, timeout=20), "back in Review")
        third = self.snap()["transcript"]
        self.say(f'  transcript v3: "{third}"')
        self.check(words(third) == words(EXPECTED_FINAL), "only the last sentence was replaced")
        self.wait_quiet()

        self.say('STEP 10  voice command "repeat the question", interrupted by a label')
        self.student_says("Repeat the question.")
        self.check(self.wait(lambda s: s["speaking"], 10, "question"), "the question is spoken again")
        self.check(self.snap()["state"] == m.REVIEW and self.snap()["transcript"] == third,
                   "still in Review with the answer unchanged")
        time.sleep(1.5)
        before = self.labels_heard()
        self.hold(4, 1.0)
        self.check(self.spoken_pad() == 4 and self.labels_heard() == before + 1, "labels still work during Review")
        self.wait_quiet()

        self.say("STEP 11  something that is not a command")
        self.student_says("Banana milkshake.")
        self.check(self.wait(lambda s: s["speaking"], 10, "reprompt"), "the station asks again instead of guessing")
        self.check(self.snap()["state"] == m.REVIEW, "still in Review")
        self.wait_quiet()

        self.say('STEP 12  voice command "submit"')
        self.student_says("Submit.")
        self.check(self.controller.finished.wait(15), "submit finished the session")
        self.check(self.wait_state(m.SUBMITTED, timeout=2), "state is Submitted")
        self.wait_quiet()
        self.hold(5, 1.0)
        self.check(self.spoken_pad() == 4, "pads do nothing after submission")
        result = self.controller.result or {}
        audit_path = Path(result.get("audit_log", ""))
        self.controller.shutdown()
        self.controller.join(timeout=5)
        self.mic.stop()
        self.verify(result, audit_path)

    # --------------------------------------------------------------- verify
    def verify(self, result: dict, audit_path: Path) -> None:
        self.say("VERIFY  audit log and results.csv")
        records = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
        events = [r["event"] for r in records]
        final = [r for r in records if r["event"] == "final_answer"]
        versions = [r for r in records if r["event"] == "transcript_version"]
        labels = [r for r in records if r["event"] == "speak" and r["speech"] == "label"]
        gestures = [r for r in records if r["event"] == "gesture"]
        states = [r["to"] for r in records if r["event"] == "state"]
        path = [s for n, s in enumerate(states) if n == 0 or states[n - 1] != s]

        self.check(len(final) == 1, "exactly one final_answer line in the audit log")
        if final:
            digest = hashlib.sha256(final[0]["text"].encode("utf-8")).hexdigest()
            self.check(final[0]["sha256"] == digest, "the logged SHA-256 is the SHA-256 of the final answer text")
            self.check(words(final[0]["text"]) == words(EXPECTED_FINAL), "the final answer is the edited answer")
        self.check([v["version"] for v in versions] == [1, 2, 3], "three transcript versions were logged")
        self.check([v["cause"] for v in versions] == ["answer", "start_again", "change_last_sentence"],
                   "each version records why it was made")
        self.check([g["pad"] for g in gestures] == [5, 9, 6, 2, 1, 4, 5],
                   "gestures logged: 5, 9, 6, 2, then 1 (ignored while recording), 4, then 5 (ignored after submit)")
        self.check([r["pad"] for r in labels] == [5, 9, 6, 2, 4], "labels spoken: pads 5, 9, 6, 2, 4")
        self.check(path == [m.QUESTION, m.EXPLORING, m.ANSWERING, m.REVIEW, m.ANSWERING, m.REVIEW,
                            m.ANSWERING, m.REVIEW, m.SUBMITTED], "states visited in the expected order")
        interrupted = [r for r in records if r["event"] == "speech_end" and not r["completed"]]
        self.check(len(interrupted) >= 3, "speech was interrupted by gestures (question, label 9, repeated question)")
        self.check(events.count("touch") == self.presses and events.count("release") == self.releases,
                   f"every touch and release the simulator made is in the log ({self.presses} touches, {self.releases} releases)")
        self.check([r["seq"] for r in records] == list(range(1, len(records) + 1)), "audit sequence numbers have no gaps")
        wavs = sorted(p.name for p in audit_path.parent.glob("recording_*.wav"))
        self.check(len(wavs) == 3, "the three recordings were saved next to the log")

        with open(OUT / "results.csv", encoding="utf-8", newline="") as handle:
            row = list(csv.DictReader(handle))[-1]
        self.check(row["session_id"] == result.get("session_id"), "results.csv has a row for this session")
        self.check(row["labels_heard"] == "5" and row["edits"] == "2", "results.csv: 5 labels heard, 2 edits")
        self.check(final and row["answer_sha256"] == final[0]["sha256"], "results.csv carries the same SHA-256")
        elapsed = float(row["time_to_submit_s"])
        self.check(60 < elapsed < 400, f"results.csv: time from question start to submit = {elapsed:.1f} s")
        latencies = [r["stt_latency_s"] for r in records if r["event"] == "recording_transcribed"]
        self.say(f"  speech-to-text latency for the three recordings: {latencies} s  (model {self.stt.name}, {self.stt.device})")

        print("\n----- results.csv (last row) -----")
        print(",".join(row.keys()))
        print(",".join(row.values()))
        print(f"\n----- audit log: {audit_path} ({len(records)} lines), touch/release lines left out below -----")
        for r in records:
            if r["event"] in ("touch", "release"):
                continue
            extra = {k: v for k, v in r.items() if k not in ("seq", "ts", "t", "session", "event")}
            if r["event"] == "session_start":
                extra = {k: extra[k] for k in ("plate_title", "input_source", "stt_model", "stt_device", "tts_voice")}
            text = json.dumps(extra, ensure_ascii=False)
            print(f"{r['seq']:>4} {r['t']:>8.3f}  {r['event']:<22} {text if len(text) < 230 else text[:227] + '...'}")

        failed = [what for ok, what in self.checks if not ok]
        print(f"\n{len(self.checks) - len(failed)} of {len(self.checks)} checks passed.")
        for what in failed:
            print("FAILED:", what)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plate", default=str(SAMPLE_PLATE), help="plate JSON (default: the sample plate)")
    parser.add_argument("--student-voice", default=None,
                        help="Piper voice for the scripted student (default: the station's own voice)")
    parser.add_argument("--stt-model", default=None, help=f"Whisper model (default {config.STT_MODEL})")
    args = parser.parse_args()
    run = DryRun(load_plate(args.plate), args.student_voice, args.stt_model)
    run.run()
    return 0 if all(ok for ok, _ in run.checks) else 1


if __name__ == "__main__":
    sys.exit(main())
