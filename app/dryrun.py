"""Scripted dry run of a whole voice-controlled exam, with no hardware and no human.

A scripted simulator presses and releases pads and the talk key through the
same calls the keyboard uses. What the "student" says while the talk key is
held is injected as text, as if the speech recogniser had heard exactly
that. Everything after that is the real thing: gesture detector, command
grammar, state machine, formatter and its safety check, Piper speech (played
to nowhere), audit log and results.csv.

    python app/dryrun.py            text injected in place of the microphone (about 20 seconds)
    python app/dryrun.py --audio    synthetic speech through the real push-to-talk
                                    listener and Whisper (needs the GPU models)

Exits 0 only if every check passes. Output goes to ./dryrun_output so real
sessions and results.csv stay clean.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kolam import config, machine as m  # noqa: E402
from kolam.formatter import FORMATTER_VERSION, check_no_additions  # noqa: E402
from kolam.plate import load_plate  # noqa: E402

SAMPLE_PLATE = config.ROOT / "tests" / "fixtures" / "sample_plate.json"
OUT = config.ROOT / "dryrun_output"

LINE_1 = "R two and R three are in parallel so R two into R three divided by R two plus R three is three ohms"
LINE_2 = "so I submit that the total is four ohms plus two ohms equals six ohms"
LINE_1_NEW = "R two and R three are in parallel so R two times R three all over R two plus R three is two ohms"
FORMATTED_1 = "R₂ and R₃ are in parallel so (R₂ × R₃) / (R₂ + R₃) is 3 Ω."
FORMATTED_2 = "So I submit that the total is 4 Ω + 2 Ω = 6 Ω."
FORMATTED_1_NEW = "R₂ and R₃ are in parallel so (R₂ × R₃) / (R₂ + R₃) is 2 Ω."


def words(text: str) -> list[str]:
    """Words only: lower case, punctuation dropped."""
    import re
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()


class TextListener:
    """Stands in for the microphone and the recogniser: when the talk key is
    released it reports the text the script queued, as one utterance."""

    def __init__(self, post):
        self.post = post
        self.next_text = ""
        self.level = 0.0
        self.in_speech = False
        self._started = None

    def start(self):
        pass

    def start_talk(self):
        self._started = time.monotonic()
        self.in_speech = True

    def stop_talk(self):
        if self._started is None:
            return
        seconds = round(time.monotonic() - self._started, 2)
        self._started, self.in_speech = None, False
        text, self.next_text = self.next_text, ""
        self.post("utterance", text=text, audio=None, seconds=seconds, latency=0.0, reason="released", skipped="")

    def shutdown(self):
        pass


class DryRun:
    def __init__(self, plate, audio: bool = False, student_voice: str | None = None, stt_model: str | None = None):
        from kolam.tts import NullSink, PiperSynth, Speaker

        self.plate = plate
        self.audio = audio
        self.checks: list[tuple[bool, str]] = []
        self.presses = 0
        self.releases = 0
        self.talks = 0
        self.t0 = time.monotonic()
        self.stt = None
        self.mic = None
        self.text_listener = None
        if audio:
            from kolam.listener import ScriptedMic
            from kolam.station import build
            self.mic = ScriptedMic()
            self.controller, self.speaker, self.stt = build(
                plate, self.mic, lambda rate: NullSink(rate, realtime=True), source_name="scripted-simulator",
                sessions_dir=OUT / "sessions", results_csv=OUT / "results.csv", log=self.say, stt_model=stt_model,
                time_limit_s=600,
            )
            self.student = PiperSynth(student_voice) if student_voice else self.speaker.synth
        else:
            from kolam.controller import Controller
            self.say("Loading the voice...")
            synth = PiperSynth()
            self.speaker = Speaker(synth, NullSink(synth.rate, realtime=True))
            self.speaker.start()

            def factory(post, is_speaking):
                self.text_listener = TextListener(post)
                return self.text_listener

            self.controller = Controller(
                plate, self.speaker, factory, "scripted-simulator",
                sessions_dir=OUT / "sessions", results_csv=OUT / "results.csv",
                info={"stt_model": "none (text injected)", "tts_voice": synth.name}, time_limit_s=600,
            )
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

    def wait_state(self, state: str, timeout: float = 30.0) -> bool:
        return self.wait(lambda s: s["state"] == state, timeout, state)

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

    def talk(self, text: str, during=None) -> None:
        """Hold the talk key, say the text, release, wait for the station to take it in."""
        self.talks += 1
        self.say(f'student holds the talk key and says: "{text}"')
        self.controller.key("talk_down")
        self.wait(lambda s: s["listening"], 3, "the microphone to open")
        if during:
            during()
        if self.audio:
            from kolam.audio_util import resample
            if text and text not in self._speech:
                self._speech[text] = resample(self.student(text), self.student.rate, config.MIC_RATE) * 0.5
            time.sleep(config.TALK_SKIP_S + 0.15)
            if text:
                time.sleep(self.mic.say(self._speech[text]) + 0.25)
            else:
                time.sleep(0.6)
        else:
            self.text_listener.next_text = text
            time.sleep(0.3)
        self.controller.key("talk_up")
        self.wait(lambda s: not s["listening"] and not s["transcribing"], 20, "the utterance to be handled")

    def labels_heard(self) -> int:
        return self.snap()["labels_heard"]

    def spoken_pad(self):
        spoken = self.snap()["spoken"]
        return spoken[0] if spoken else None

    def formatted(self) -> list[str]:
        return [line["formatted"] for line in self.snap()["lines"]]

    # -------------------------------------------------------------- script
    def run(self) -> None:
        self.t0 = time.monotonic()
        self.controller.start()
        same = (lambda a, b: words(a) == words(b)) if self.audio else (lambda a, b: a == b)

        self.say("STEP 1  the question is read; the student asks for it again and for the parts")
        self.check(self.wait_state(m.QUESTION, timeout=5), "state is Question while the question is read")
        self.check(self.wait(lambda s: s["speaking"], 5, "speech"), "the station is speaking the question")
        self.talk("read the question")
        self.check(self.snap()["state"] == m.EXPLORING and self.wait(lambda s: s["speaking"], 5, "speech"),
                   "'read the question' is a command: the question is read again")
        self.talk("list the parts")
        self.check(self.wait(lambda s: s["speaking"], 5, "speech"), "'list the parts' is answered")

        self.say("STEP 2  pads: double tap 5, hold 9")
        self.double_tap(5)
        self.check(self.wait(lambda s: s["spoken"] and s["spoken"][0] == 5, 2, "label 5"), "double tap spoke pad 5")
        self.check(self.snap()["spoken"][1] == self.plate.labels[5], "the words spoken are the plate's label for pad 5")
        time.sleep(1.0)
        self.hold(9, 1.0)
        self.check(self.wait(lambda s: s["spoken"] and s["spoken"][0] == 9, 2, "label 9"), "hold spoke pad 9")
        time.sleep(0.6)

        self.say("STEP 3  'start answer', with a pad double tapped while the talk key is held")
        before = self.labels_heard()

        def tap_while_talking():
            self.double_tap(6)
            time.sleep(0.6)
            self.check(self.spoken_pad() == 9, "a pad touched while the microphone is open is not spoken yet")

        self.talk("start answer", during=tap_while_talking)
        self.check(self.snap()["state"] == m.ANSWERING, "'start answer' moved the state to Answering")
        self.check(self.wait(lambda s: s["spoken"] and s["spoken"][0] == 6, 3, "label 6")
                   and self.labels_heard() == before + 1, "the queued pad 6 was spoken after the talk key was released")

        self.say("STEP 4  line 1 (grouping is ambiguous, so the station asks), then yes")
        self.talk(LINE_1)
        snap = self.snap()
        self.check(len(snap["lines"]) == 1 and same(snap["lines"][0]["transcript"], LINE_1),
                   "line 1: the transcript is what was said, word for word")
        self.check(same(snap["lines"][0]["formatted"], FORMATTED_1), f"line 1 formatted: {snap['lines'][0]['formatted']}")
        self.check(snap["lines"][0]["ambiguous"] and "yes" in snap["waiting_for"],
                   "line 1 is marked ambiguous and the station is waiting for yes or the line again")
        self.talk("yes")
        self.check(self.snap()["lines"][0]["confirmed"] is True and len(self.snap()["lines"]) == 1,
                   "'yes' confirmed the grouping and was not added to the answer")

        self.say("STEP 5  'new line', then line 2, which contains the word 'submit' and is still dictation")
        self.talk("new line")
        self.talk(LINE_2)
        snap = self.snap()
        self.check(snap["state"] == m.ANSWERING and len(snap["lines"]) == 2,
                   "a long utterance containing 'submit' is dictation: still Answering, two lines")
        self.check(same(snap["lines"][1]["formatted"], FORMATTED_2), f"line 2 formatted: {snap['lines'][1]['formatted']}")

        self.say("STEP 6  a pad while answering, an empty talk, then 'change line one'")
        before = self.labels_heard()
        self.double_tap(2)
        self.check(self.wait(lambda s: s["spoken"] and s["spoken"][0] == 2, 2, "label 2")
                   and self.labels_heard() == before + 1, "pads still speak while Answering")
        time.sleep(0.8)
        self.talk("")
        self.check(len(self.snap()["lines"]) == 2, "an empty talk changes nothing")
        self.talk("change line one")
        self.check(self.snap()["waiting_for"] == "new line 1", "the station is waiting for the new line 1")
        self.talk(LINE_1_NEW)
        snap = self.snap()
        self.check(len(snap["lines"]) == 2 and same(snap["lines"][0]["formatted"], FORMATTED_1_NEW)
                   and same(snap["lines"][1]["formatted"], FORMATTED_2), "line 1 was replaced, line 2 untouched")
        self.check(not snap["lines"][0]["ambiguous"] and snap["edits"] == 1,
                   "'all over' made the grouping explicit: not ambiguous; one edit counted")

        self.say("STEP 7  'done', 'submit' then 'no' (cancel), an unknown phrase, 'submit' then 'yes'")
        self.talk("done")
        self.check(self.snap()["state"] == m.REVIEW and self.wait(lambda s: s["speaking"], 5, "read-back"),
                   "'done' moved to Review and the answer is read back")
        self.talk("submit")
        self.check(self.snap()["state"] == m.REVIEW and self.snap()["waiting_for"] == "yes or no",
                   "'submit' asks for yes or no first")
        self.talk("no")
        self.check(self.snap()["state"] == m.REVIEW and not self.controller.finished.is_set()
                   and self.snap()["waiting_for"] == "", "'no' cancelled the submit")
        self.talk("what do I do now")
        self.check(self.snap()["state"] == m.REVIEW and len(self.snap()["lines"]) == 2,
                   "an unknown phrase in Review changes nothing")
        self.talk("submit")
        self.talk("yes")
        self.check(self.controller.finished.wait(10), "'submit' then 'yes' finished the session")
        self.check(self.wait_state(m.SUBMITTED, timeout=2), "state is Submitted")
        result = self.controller.result or {}
        before = self.labels_heard()
        time.sleep(0.5)
        self.double_tap(4)
        self.check(self.wait(lambda s: s["spoken"] and s["spoken"][0] == 4, 2, "label 4")
                   and self.labels_heard() == before + 1, "pads still speak after submission")
        time.sleep(1.0)

        audit_path = Path(result.get("audit_log", ""))
        self.controller.shutdown()
        self.controller.join(timeout=5)
        if self.mic is not None:
            self.mic.stop()
        self.verify(result, audit_path)

    # --------------------------------------------------------------- verify
    def verify(self, result: dict, audit_path: Path) -> None:
        self.say("VERIFY  audit log and results.csv")
        same = (lambda a, b: words(a) == words(b)) if self.audio else (lambda a, b: a == b)
        records = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
        events = [r["event"] for r in records]

        def of(event):
            return [r for r in records if r["event"] == event]

        final = of("final_answer")
        self.check(len(final) == 1, "exactly one final_answer line in the audit log")
        lines = final[0]["lines"] if final else []
        self.check(len(lines) == 2 and all(set(line) == {"transcript", "formatted"} for line in lines),
                   "final_answer has two lines, each with a transcript field and a formatted field")
        if len(lines) == 2:
            self.check(same(lines[0]["transcript"], LINE_1_NEW) and same(lines[1]["transcript"], LINE_2),
                       "the final transcripts are the words that were said")
            self.check(same(lines[0]["formatted"], FORMATTED_1_NEW) and same(lines[1]["formatted"], FORMATTED_2),
                       "the final formatted lines are the exam-format lines")
            self.check(all(check_no_additions(line["transcript"], line["formatted"]) for line in lines),
                       "re-running the no-additions check on the logged lines passes")
            self.check(final[0]["sha256"] == m.answer_sha256(lines),
                       "the logged SHA-256 is the SHA-256 over both transcripts and both formatted lines")
        self.check(bool(final) and final[0]["formatter_version"] == FORMATTER_VERSION
                   and of("session_start")[0]["formatter_version"] == FORMATTER_VERSION,
                   f"FORMATTER_VERSION {FORMATTER_VERSION} is logged at session start and with the final answer")
        answer_lines = of("answer_line")
        self.check(len(answer_lines) == 3 and all("transcript" in r and "formatted" in r for r in answer_lines),
                   "every answer line written (3: two dictated, one changed) logs transcript and formatted")
        self.check([r["cause"] for r in answer_lines] == ["dictation", "dictation", "change"],
                   "each line records why it was written")
        self.check(not of("formatter_fallback"), "no line needed the transcript fallback")
        ambiguity = of("ambiguity_answer")
        self.check(len(ambiguity) == 1 and ambiguity[0]["confirmed"] is True, "the answer to 'is that right?' is logged")
        confirms = [(r["command"], r["confirmed"]) for r in of("confirm")]
        self.check(confirms == [("submit", False), ("submit", True)], "both submit confirmations are logged: no, then yes")
        commands = [r["name"] for r in of("command")]
        self.check(commands == ["read_question", "list_parts", "start_answer", "new_line", "change_line",
                                "done", "submit", "submit"], f"commands logged in order: {commands}")
        self.check(len(of("utterance")) == self.talks and len(of("talk_start")) == self.talks,
                   f"every hold of the talk key is logged ({self.talks})")
        self.check(len(of("nothing_heard")) == 1 and len(of("not_understood")) == 1,
                   "the empty talk and the unknown phrase are logged as such")
        self.check([r["pad"] for r in of("label_queued")] == [6], "the pad touched during a talk is logged as queued")
        labels = [r["pad"] for r in of("speak") if r["speech"] == "label"]
        self.check(labels == [5, 9, 6, 2, 4], f"labels spoken: {labels}")
        states = [r["to"] for r in of("state")]
        self.check(states == [m.QUESTION, m.EXPLORING, m.ANSWERING, m.REVIEW, m.SUBMITTED],
                   "states visited in the expected order")
        self.check(events.count("touch") == self.presses and events.count("release") == self.releases,
                   f"every touch and release is in the log ({self.presses} touches, {self.releases} releases)")
        self.check([r["seq"] for r in records] == list(range(1, len(records) + 1)), "audit sequence numbers have no gaps")
        if self.audio:
            wavs = sorted(p.name for p in audit_path.parent.glob("talk_*.wav"))
            self.check(len(wavs) == self.talks, f"every talk was saved as a wav next to the log ({len(wavs)})")
            latencies = [r["stt_latency_s"] for r in of("utterance")]
            self.say(f"  speech-to-text latency per talk: {latencies} s  (model {self.stt.name}, {self.stt.device})")

        with open(OUT / "results.csv", encoding="utf-8", newline="") as handle:
            row = list(csv.DictReader(handle))[-1]
        self.check(row["session_id"] == result.get("session_id"), "results.csv has a row for this session")
        self.check(row["labels_heard"] == "4" and row["edits"] == "1", "results.csv: 4 labels heard before submit, 1 edit")
        self.check(bool(final) and row["answer_sha256"] == final[0]["sha256"], "results.csv carries the same SHA-256")
        self.check(len(lines) == 2 and row["answer_formatted"] == "\n".join(line["formatted"] for line in lines)
                   and row["answer_transcript"] == "\n".join(line["transcript"] for line in lines)
                   and row["formatter_version"] == FORMATTER_VERSION,
                   "results.csv carries the formatted answer, the transcript and the formatter version")

        print("\n----- results.csv (last row) -----")
        for key, value in row.items():
            print(f"{key:<20} {value!r}")
        print(f"\n----- audit log: {audit_path} ({len(records)} lines), touch/release lines left out below -----")
        for r in records:
            if r["event"] in ("touch", "release"):
                continue
            extra = {k: v for k, v in r.items() if k not in ("seq", "ts", "t", "session", "event")}
            if r["event"] == "session_start":
                extra = {k: extra.get(k) for k in ("plate_title", "input_source", "stt_model", "tts_voice",
                                                   "formatter_version", "time_limit_s")}
            text = json.dumps(extra, ensure_ascii=False)
            print(f"{r['seq']:>4} {r['t']:>8.3f}  {r['event']:<20} {text if len(text) < 260 else text[:257] + '...'}")

        failed = [what for ok, what in self.checks if not ok]
        print(f"\n{len(self.checks) - len(failed)} of {len(self.checks)} checks passed.")
        for what in failed:
            print("FAILED:", what)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plate", default=str(SAMPLE_PLATE), help="plate JSON (default: the sample plate)")
    parser.add_argument("--audio", action="store_true",
                        help="play synthetic speech through the real listener and Whisper instead of injecting text")
    parser.add_argument("--student-voice", default=None,
                        help="with --audio: Piper voice for the scripted student (default: the station's own voice)")
    parser.add_argument("--stt-model", default=None, help=f"with --audio: Whisper model (default {config.STT_MODEL})")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run = DryRun(load_plate(args.plate), args.audio, args.student_voice, args.stt_model)
    run.run()
    return 0 if all(ok for ok, _ in run.checks) else 1


if __name__ == "__main__":
    sys.exit(main())
