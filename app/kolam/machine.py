"""Exam flow state machine, voice controlled.

Pure logic: no audio, no clock, no files. Each method takes the current time
and returns a list of actions for the controller to carry out.

    QUESTION -> EXPLORING -> ANSWERING <-> REVIEW -> SUBMITTED

The student has two inputs: the pads (gesture()) and one talk key. Whatever
was said while the talk key was held arrives as one utterance(). An
utterance is a command only if the whole of it is a command (commands.py);
in ANSWERING everything else is dictation and becomes part of the answer.

The answer is a list of lines. Each line keeps the exact words heard
(transcript) and the exam-format version derived from them (formatted, see
formatter.py).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from . import commands as c
from .formatter import FORMATTER_VERSION, safe_format

QUESTION = "Question"
EXPLORING = "Exploring"
ANSWERING = "Answering"
REVIEW = "Review"
SUBMITTED = "Submitted"
STATES = (QUESTION, EXPLORING, ANSWERING, REVIEW, SUBMITTED)

EXPLORE_HINT = (
    "Explore the diagram with your hands. Double tap a part, or hold it still, to hear its name. "
    "Hold the talk key to speak. Say help to hear what you can say."
)
ANSWER_HINT = (
    "Answer started. Hold the talk key and say your answer, one step at a time. "
    "Say new line for the next step, and done when you finish."
)
REVIEW_OPTIONS = "Say submit, or say change line and its number."
UNKNOWN = "Sorry, I didn't catch that. Say help to hear what you can say."
CONFIRM_SUBMIT = "Submit your answer? Say yes to submit, or no to keep working."
CONFIRM_START_AGAIN = "Start again? This clears your whole answer. Say yes to clear it, or no to keep it."
CANCELLED = "Cancelled. Nothing was changed."
SUBMITTED_TEXT = "Your answer has been submitted. Thank you."

# Pad positions in reading order (pad 1 is bottom left, pad 9 top right).
POSITIONS = (
    (7, "Top left"), (8, "Top middle"), (9, "Top right"),
    (4, "Middle left"), (5, "Centre"), (6, "Middle right"),
    (1, "Bottom left"), (2, "Bottom middle"), (3, "Bottom right"),
)

ALWAYS = (c.READ_QUESTION, c.LIST_PARTS, c.TIME, c.HELP, c.LOUDER, c.SOFTER, c.SLOWER, c.FASTER, c.STOP)
VALID = {
    QUESTION: (c.START_ANSWER,) + ALWAYS,
    EXPLORING: (c.START_ANSWER,) + ALWAYS,
    ANSWERING: (c.NEW_LINE, c.READ_BACK, c.CHANGE_LINE, c.DELETE_LINE, c.START_AGAIN, c.DONE) + ALWAYS,
    REVIEW: (c.SUBMIT, c.READ_BACK, c.CHANGE_LINE, c.DELETE_LINE, c.START_AGAIN, c.START_ANSWER, c.DONE) + ALWAYS,
    SUBMITTED: (c.READ_BACK,) + ALWAYS,
}
# Commands that leave a pending "change line" waiting for its new words.
PASSIVE = (c.READ_QUESTION, c.LIST_PARTS, c.READ_BACK, c.TIME, c.HELP, c.LOUDER, c.SOFTER, c.SLOWER, c.FASTER, c.STOP)
HELP_NAMES = {c.CHANGE_LINE: "change line and its number", c.DELETE_LINE: "delete line and its number"}

_CUE = re.compile(r"[,.;]?\s*\b(?:new line|next step)\b[,.;]?\s*", re.IGNORECASE)


# ------------------------------------------------------------------ actions
@dataclass(frozen=True)
class Say:
    text: str
    tag: str
    kind: str = "prompt"      # prompt | question | label | readback
    pad: int | None = None


@dataclass(frozen=True)
class Earcon:
    name: str                 # ok | low   (open and close are played by the controller)


@dataclass(frozen=True)
class Adjust:
    what: str                 # volume | rate
    direction: int            # +1 or -1


@dataclass(frozen=True)
class StopSpeech:
    pass


@dataclass(frozen=True)
class Log:
    event: str
    data: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Finish:
    lines: tuple              # ({"transcript": ..., "formatted": ...}, ...)
    sha256: str
    elapsed_s: float
    labels_heard: int
    edits: int


@dataclass
class Line:
    transcript: str           # exact words heard, untouched
    formatted: str            # derived: notation and layout only
    speech: str               # the formatted line as it is read back
    ambiguous: bool = False
    fallback: bool = False
    confirmed: bool | None = None       # answer to "is that right?" for an ambiguous line


def answer_record(lines) -> list[dict]:
    return [{"transcript": line.transcript, "formatted": line.formatted} for line in lines]


def answer_sha256(record: list[dict]) -> str:
    """SHA-256 over the whole answer: every line's transcript and formatted text."""
    text = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def spoken_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    minutes, secs = divmod(seconds, 60)
    parts = []
    if minutes:
        parts.append(f"{minutes} minute" + ("" if minutes == 1 else "s"))
    if secs or not minutes:
        parts.append(f"{secs} second" + ("" if secs == 1 else "s"))
    return " ".join(parts)


class ExamMachine:
    def __init__(self, question: str, labels: dict, time_limit_s: float | None = None, formatter=safe_format):
        self.question = question
        self.labels = dict(labels)
        self.time_limit_s = time_limit_s
        self.format = formatter
        self.state = QUESTION
        self.lines: list[Line] = []
        self.open_line = False            # the next dictation continues the last line
        self.pending: c.Command | None = None       # destructive command waiting for yes / no
        self.pending_ambiguous: int | None = None   # line index waiting for "is that right?"
        self.change_target: int | None = None       # line index the next dictation replaces
        self.labels_heard = 0
        self.edits = 0
        self.started_at: float | None = None
        self.last_pad: int | None = None
        self._tag_n = 0
        self._question_tag = None

    # ---------------------------------------------------------------- helpers
    def _tag(self, name: str) -> str:
        self._tag_n += 1
        return f"{name}#{self._tag_n}"

    def _say(self, text: str, name: str = "prompt", kind: str = "prompt") -> Say:
        return Say(text, self._tag(name), kind=kind)

    def _set_state(self, state: str, out: list) -> None:
        if state != self.state:
            out.append(Log("state", {"from": self.state, "to": state}))
        self.state = state

    @property
    def waiting_for(self) -> str:
        """What the next utterance will be taken as (shown on screen)."""
        if self.pending is not None:
            return "yes or no"
        if self.pending_ambiguous is not None:
            return f"yes, or line {self.pending_ambiguous + 1} again"
        if self.change_target is not None:
            return f"new line {self.change_target + 1}"
        return ""

    def _line_count(self) -> str:
        n = len(self.lines)
        return "no lines" if n == 0 else f"{n} line" + ("" if n == 1 else "s")

    def _line_speech(self, index: int) -> str:
        return f"Line {index + 1}: {self.lines[index].speech}."

    def _all_lines_speech(self) -> str:
        if not self.lines:
            return "Your answer has no lines yet."
        return f"Your answer has {self._line_count()}. " + " ".join(self._line_speech(i) for i in range(len(self.lines)))

    def _store_line(self, index: int | None, transcript: str, cause: str, heard: str, out: list) -> int:
        """Format and store one line (index None = append). Returns its index."""
        result = self.format(transcript)
        line = Line(transcript, result.text, result.speech, result.ambiguous, result.fallback)
        if index is None:
            self.lines.append(line)
            index = len(self.lines) - 1
        else:
            self.lines[index] = line
        if result.fallback:
            out.append(Log("formatter_fallback", {
                "line": index + 1, "transcript": transcript, "reason": result.reason,
                "formatter_version": FORMATTER_VERSION,
            }))
        out.append(Log("answer_line", {
            "line": index + 1, "cause": cause, "heard": heard,
            "transcript": line.transcript, "formatted": line.formatted,
            "ambiguous": line.ambiguous, "fallback": line.fallback, "formatter_version": FORMATTER_VERSION,
        }))
        return index

    def _after_line(self, index: int) -> str:
        """Read one line back; if its grouping was a guess, ask."""
        line = self.lines[index]
        if line.ambiguous:
            self.pending_ambiguous = index
            return f"Line {index + 1}. I wrote: {line.speech}. Is that right? Say yes, or say the line again."
        return self._line_speech(index)

    def _resolve_line(self, arg) -> int | None:
        if not self.lines:
            return None
        if arg == c.LAST:
            return len(self.lines) - 1
        if isinstance(arg, int) and 1 <= arg <= len(self.lines):
            return arg - 1
        return None

    # ----------------------------------------------------------------- events
    def start(self, t: float) -> list:
        self.started_at = t
        self._question_tag = self._tag("question")
        return [
            Log("state", {"from": None, "to": QUESTION}),
            Say(f"Question. {self.question} {EXPLORE_HINT}", self._question_tag, kind="question"),
        ]

    def gesture(self, kind: str, pad: int, t: float) -> list:
        """A deliberate touch. Pads speak in every state."""
        out: list = []
        if self.state == QUESTION:
            self._set_state(EXPLORING, out)
        self.labels_heard += 1
        self.last_pad = pad
        out.append(Say(self.labels[pad], self._tag("label"), kind="label", pad=pad))
        return out

    def speech_finished(self, tag: str, completed: bool, t: float) -> list:
        out: list = []
        if tag == self._question_tag and self.state == QUESTION:
            self._set_state(EXPLORING, out)
        return out

    def utterance(self, text: str, t: float, source: str = "voice") -> list:
        """Everything said during one hold of the talk key."""
        out: list = []
        text = " ".join(text.split())
        if not text:
            out += [Log("nothing_heard", {"state": self.state}), Earcon("low")]
            return out
        command = c.parse_command(text)

        # 1. a destructive command is waiting for yes / no: anything but yes cancels
        if self.pending is not None:
            pending, self.pending = self.pending, None
            confirmed = command is not None and command.name == c.YES
            out.append(Log("confirm", {"command": pending.name, "arg": pending.arg, "answer": text,
                                       "confirmed": confirmed, "source": source}))
            if confirmed:
                out.append(Earcon("ok"))
                self._perform(pending, t, out)
            else:
                out += [Earcon("ok"), self._say(CANCELLED, "cancelled")]
            return out

        # 2. an ambiguous line is waiting for "is that right?"
        if self.pending_ambiguous is not None:
            index, self.pending_ambiguous = self.pending_ambiguous, None
            line = self.lines[index] if index < len(self.lines) else None
            if line is not None and command is not None and command.name == c.YES:
                line.confirmed = True
                out += [Log("ambiguity_answer", {"line": index + 1, "answer": text, "confirmed": True,
                                                 "formatted": line.formatted}),
                        Earcon("ok"), self._say(f"Line {index + 1} kept.", "kept")]
                return out
            if line is not None and command is not None and command.name == c.NO:
                line.confirmed = False
                self.change_target = index
                out += [Log("ambiguity_answer", {"line": index + 1, "answer": text, "confirmed": False}),
                        Earcon("ok"), self._say(f"Say line {index + 1} again.", "again")]
                return out
            if line is not None and command is None:
                line.confirmed = False
                out.append(Log("ambiguity_answer", {"line": index + 1, "answer": text, "confirmed": False,
                                                    "replaced": True}))
                self.change_target = index      # the line said again replaces it, below
            elif line is not None:
                out.append(Log("ambiguity_answer", {"line": index + 1, "answer": text, "confirmed": None}))

        # 3. a bare yes / no with nothing to answer
        if command is not None and command.name in (c.YES, c.NO):
            command = None

        # 4. commands
        if command is not None:
            if self.change_target is not None and command.name not in PASSIVE:
                out.append(Log("change_cancelled", {"line": self.change_target + 1, "by": command.name}))
                self.change_target = None
            if command.name not in VALID[self.state]:
                out.append(Log("command_ignored", {"name": command.name, "text": text, "state": self.state,
                                                   "source": source}))
                out += [Earcon("low"), self._say(self._not_now(command), "not_now")]
                return out
            out.append(Log("command", {"name": command.name, "arg": command.arg, "text": text,
                                       "state": self.state, "source": source}))
            out.append(Earcon("ok"))
            self._command(command, t, out)
            return out

        # 5. not a command
        if self.change_target is not None and self.state in (ANSWERING, REVIEW):
            self._replace_line(text, out)
            return out
        if self.state == ANSWERING:
            self._dictate(text, out)
            return out
        out += [Log("not_understood", {"text": text, "state": self.state}),
                Earcon("low"), self._say(UNKNOWN, "unknown")]
        return out

    # ---------------------------------------------------------------- dictation
    def _dictate(self, text: str, out: list) -> None:
        pieces = _CUE.split(text)
        ends_with_cue = bool(_CUE.search(text)) and not pieces[-1].strip()
        touched: list[int] = []
        for position, piece in enumerate(pieces):
            piece = piece.strip()
            if position > 0:
                self.open_line = False          # a cue was said before this piece
            if not piece:
                continue
            if self.open_line and self.lines:
                index = len(self.lines) - 1
                self._store_line(index, self.lines[index].transcript + " " + piece, "continued", text, out)
            else:
                index = self._store_line(None, piece, "dictation", text, out)
            self.open_line = True
            if index not in touched:
                touched.append(index)
        if ends_with_cue:
            self.open_line = False
        if not touched:                         # only cue words were said
            out += [Earcon("ok"), self._say("New line.", "new_line")]
            return
        spoken = [self._line_speech(i) for i in touched[:-1]] + [self._after_line(touched[-1])]
        out.append(self._say(" ".join(spoken), "readback", kind="readback"))

    def _replace_line(self, text: str, out: list) -> None:
        index, self.change_target = self.change_target, None
        if index >= len(self.lines):
            out += [Earcon("low"), self._say(UNKNOWN, "unknown")]
            return
        old = self.lines[index]
        self.edits += 1
        out.append(Log("line_replaced", {"line": index + 1, "old_transcript": old.transcript,
                                         "old_formatted": old.formatted, "edits": self.edits}))
        self._store_line(index, text, "change", text, out)
        if index == len(self.lines) - 1:
            self.open_line = True
        spoken = self._after_line(index)
        if self.state == REVIEW and self.pending_ambiguous is None:
            spoken += " " + REVIEW_OPTIONS
        out.append(self._say(spoken, "readback", kind="readback"))

    # ----------------------------------------------------------------- commands
    def _not_now(self, command: c.Command) -> str:
        if command.name == c.SUBMIT and self.state == ANSWERING:
            return "Say done first, to hear your answer. Then say submit."
        if self.state == SUBMITTED:
            return "Your answer is already submitted and cannot be changed."
        if command.name == c.START_ANSWER and self.state == ANSWERING:
            return "You are already answering. Hold the talk key and say your answer."
        if command.name in (c.NEW_LINE, c.READ_BACK, c.CHANGE_LINE, c.DELETE_LINE, c.START_AGAIN, c.DONE, c.SUBMIT):
            return "You have not started your answer. Say start answer."
        return "You cannot do that now. Say help to hear what you can say."

    def _command(self, command: c.Command, t: float, out: list) -> None:
        name = command.name
        if name == c.READ_QUESTION:
            if self.state == QUESTION:
                self._set_state(EXPLORING, out)
            out.append(self._say(f"Question. {self.question}", "question", kind="question"))
        elif name == c.LIST_PARTS:
            parts = " ".join(f"{where}: {self.labels[pad]}." for pad, where in POSITIONS if self.labels.get(pad))
            out.append(self._say(parts, "parts"))
        elif name == c.START_ANSWER:
            self._set_state(ANSWERING, out)
            if self.lines:
                self.open_line = False
                out.append(self._say(f"Back to your answer. It has {self._line_count()}. "
                                     "What you say next is added as a new line.", "answer"))
            else:
                out.append(self._say(ANSWER_HINT, "answer"))
        elif name == c.NEW_LINE:
            self.open_line = False
            out.append(self._say("New line.", "new_line"))
        elif name == c.READ_BACK:
            text = self._all_lines_speech()
            if self.state == REVIEW:
                text += " " + REVIEW_OPTIONS
            out.append(self._say(text, "readback", kind="readback"))
        elif name in (c.CHANGE_LINE, c.DELETE_LINE):
            index = self._resolve_line(command.arg)
            if index is None:
                wanted = "last line" if command.arg == c.LAST else f"line {command.arg}"
                out.append(self._say(f"There is no {wanted}. Your answer has {self._line_count()}.", "no_line"))
            elif name == c.CHANGE_LINE:
                self.change_target = index
                out.append(self._say(f"Say the new line {index + 1}.", "change"))
            else:
                self.pending = c.Command(c.DELETE_LINE, index + 1)
                out.append(self._say(f"Delete line {index + 1}? Say yes to delete it, or no to keep it.", "confirm"))
        elif name == c.START_AGAIN:
            self.pending = command
            out.append(self._say(CONFIRM_START_AGAIN, "confirm"))
        elif name == c.DONE:
            if not self.lines:
                out.append(self._say("You have not said an answer yet. Hold the talk key and say your answer.", "empty"))
            else:
                self._set_state(REVIEW, out)
                out.append(self._say(f"{self._all_lines_speech()} {REVIEW_OPTIONS}", "readback", kind="readback"))
        elif name == c.SUBMIT:
            if not self.lines:
                out.append(self._say("Your answer has no lines, so there is nothing to submit.", "empty"))
            else:
                self.pending = command
                out.append(self._say(CONFIRM_SUBMIT, "confirm"))
        elif name == c.TIME:
            elapsed = t - (self.started_at if self.started_at is not None else t)
            text = f"You have used {spoken_duration(elapsed)}."
            if self.time_limit_s:
                left = self.time_limit_s - elapsed
                text += f" You have {spoken_duration(left)} left." if left > 0 else " The time limit has passed."
            out.append(self._say(text, "time"))
        elif name == c.HELP:
            names = [HELP_NAMES[n] if n in HELP_NAMES else c.canonical_phrase(n) for n in VALID[self.state]]
            out.append(self._say("You can say: " + ", ".join(names) + ".", "help"))
        elif name in (c.LOUDER, c.SOFTER):
            out += [Adjust("volume", 1 if name == c.LOUDER else -1), self._say(name.capitalize() + ".", "adjust")]
        elif name in (c.FASTER, c.SLOWER):
            out += [Adjust("rate", 1 if name == c.FASTER else -1), self._say(name.capitalize() + ".", "adjust")]
        elif name == c.STOP:
            out.append(StopSpeech())

    def _perform(self, command: c.Command, t: float, out: list) -> None:
        """Carry out a destructive command that was confirmed with yes."""
        if command.name == c.DELETE_LINE:
            index = command.arg - 1
            if index >= len(self.lines):
                return
            old = self.lines.pop(index)
            self.edits += 1
            self.open_line = False
            self.change_target = self.pending_ambiguous = None
            out.append(Log("line_deleted", {"line": index + 1, "transcript": old.transcript,
                                            "formatted": old.formatted, "edits": self.edits}))
            text = f"Line {index + 1} deleted. Your answer has {self._line_count()}."
            if self.state == REVIEW and not self.lines:
                self._set_state(ANSWERING, out)
            elif self.state == REVIEW:
                text += " " + REVIEW_OPTIONS
            out.append(self._say(text, "deleted"))
        elif command.name == c.START_AGAIN:
            self.edits += 1
            out.append(Log("answer_cleared", {"lines": answer_record(self.lines), "edits": self.edits}))
            self.lines = []
            self.open_line = False
            self.change_target = self.pending_ambiguous = None
            self._set_state(ANSWERING, out)
            out.append(self._say("Your answer is cleared. Hold the talk key and say your answer.", "cleared"))
        elif command.name == c.SUBMIT:
            record = answer_record(self.lines)
            digest = answer_sha256(record)
            elapsed = round(t - (self.started_at if self.started_at is not None else t), 3)
            self._set_state(SUBMITTED, out)
            out.append(Log("final_answer", {
                "lines": record, "sha256": digest, "formatter_version": FORMATTER_VERSION,
                "ambiguous_lines": [{"line": i + 1, "confirmed": line.confirmed}
                                    for i, line in enumerate(self.lines) if line.ambiguous],
                "fallback_lines": [i + 1 for i, line in enumerate(self.lines) if line.fallback],
                "elapsed_s": elapsed, "labels_heard": self.labels_heard, "edits": self.edits,
            }))
            out.append(Finish(tuple(record), digest, elapsed, self.labels_heard, self.edits))
            out.append(self._say(SUBMITTED_TEXT, "submitted"))
