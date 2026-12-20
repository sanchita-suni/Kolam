"""Exam flow state machine.

Pure logic: no audio, no clock, no files. Each method takes the current time
and returns a list of actions for the controller to carry out.

    QUESTION -> EXPLORING -> ANSWERING -> REVIEW -> SUBMITTED
                    ^            ^           |
                    |            +-----------+  start again / change the last sentence
                    +-- nothing heard, no answer yet
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

QUESTION = "Question"
EXPLORING = "Exploring"
ANSWERING = "Answering"
REVIEW = "Review"
SUBMITTED = "Submitted"
STATES = (QUESTION, EXPLORING, ANSWERING, REVIEW, SUBMITTED)

# Commands (see commands.py for how spoken text maps to these)
CMD_ANSWER = "answer"
CMD_SUBMIT = "submit"
CMD_START_AGAIN = "start_again"
CMD_CHANGE_LAST = "change_last_sentence"
CMD_REPEAT = "repeat_question"

MODE_FULL = "full"
MODE_LAST_SENTENCE = "last_sentence"

EXPLORE_HINT = (
    "Explore the diagram with your hands. Double tap a part, or hold it still, "
    "to hear its name. When you are ready, say answer."
)
REVIEW_OPTIONS = "Say submit, start again, change the last sentence, or repeat the question."


# ------------------------------------------------------------------ actions
@dataclass(frozen=True)
class Say:
    text: str
    tag: str
    kind: str = "prompt"      # prompt | question | label | readback
    pad: int | None = None


@dataclass(frozen=True)
class Beep:
    pass


@dataclass(frozen=True)
class StartRecording:
    mode: str


@dataclass(frozen=True)
class StopRecording:
    pass


@dataclass(frozen=True)
class Log:
    event: str
    data: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Finish:
    final_answer: str
    sha256: str
    elapsed_s: float
    labels_heard: int
    edits: int


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT.split(text.strip()) if s]


def answer_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ExamMachine:
    def __init__(self, question: str, labels: dict):
        self.question = question
        self.labels = dict(labels)
        self.state = QUESTION
        self.phase = ""               # within ANSWERING: prompt | recording | transcribing
        self.mode = MODE_FULL
        self.transcript = ""
        self.version = 0
        self.labels_heard = 0
        self.edits = 0
        self.started_at: float | None = None
        self.last_pad: int | None = None
        self._tag_n = 0
        self._question_tag = None
        self._rec_tag = None

    # ---------------------------------------------------------------- helpers
    def _tag(self, name: str) -> str:
        self._tag_n += 1
        return f"{name}#{self._tag_n}"

    def _set_state(self, state: str, out: list, phase: str = "") -> None:
        if state != self.state or phase != self.phase:
            out.append(Log("state", {"from": self.state, "to": state, "phase": phase}))
        self.state = state
        self.phase = phase

    def _readback(self, lead: str = "You said: ") -> Say:
        return Say(f"{lead}{self.transcript} {REVIEW_OPTIONS}", self._tag("readback"), kind="readback")

    def _begin_recording_prompt(self, mode: str, out: list) -> None:
        self.mode = mode
        self._set_state(ANSWERING, out, "prompt")
        self._rec_tag = self._tag("rec_prompt")
        text = (
            "Say the new last sentence after the beep."
            if mode == MODE_LAST_SENTENCE
            else "Speak your answer after the beep."
        )
        out.append(Say(text, self._rec_tag))

    # ----------------------------------------------------------------- events
    def start(self, t: float) -> list:
        self.started_at = t
        self._question_tag = self._tag("question")
        return [
            Log("state", {"from": None, "to": QUESTION, "phase": ""}),
            Say(f"Question. {self.question} {EXPLORE_HINT}", self._question_tag, kind="question"),
        ]

    def gesture(self, kind: str, pad: int, t: float) -> list:
        out: list = []
        if self.state not in (QUESTION, EXPLORING, REVIEW):
            out.append(Log("gesture_ignored", {"pad": pad, "kind": kind, "state": self.state}))
            return out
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
        elif tag == self._rec_tag and self.state == ANSWERING and self.phase == "prompt":
            self._set_state(ANSWERING, out, "recording")
            out += [Beep(), StartRecording(self.mode)]
        return out

    def space(self, t: float) -> list:
        """Space bar: the keyboard stand-in for saying 'answer', and the way to
        end a recording without waiting for the silence timeout."""
        if self.state in (QUESTION, EXPLORING):
            return self.command(CMD_ANSWER, t, source="key")
        if self.state == ANSWERING and self.phase == "recording":
            out: list = []
            self._set_state(ANSWERING, out, "transcribing")
            out.append(StopRecording())
            return out
        return []

    def recording_ended(self, t: float) -> list:
        """The recorder stopped on its own (silence or time limit)."""
        out: list = []
        if self.state == ANSWERING and self.phase == "recording":
            self._set_state(ANSWERING, out, "transcribing")
        return out

    def command(self, name: str, t: float, source: str = "voice") -> list:
        out: list = []

        def accepted():
            out.append(Log("command", {"name": name, "source": source, "state": self.state}))

        if name == CMD_ANSWER and self.state in (QUESTION, EXPLORING):
            accepted()
            self._begin_recording_prompt(MODE_FULL, out)
        elif name == CMD_REPEAT and self.state in (QUESTION, EXPLORING, REVIEW):
            accepted()
            tail = REVIEW_OPTIONS if self.state == REVIEW else "When you are ready, say answer."
            if self.state == QUESTION:
                self._set_state(EXPLORING, out)
            out.append(Say(f"Question. {self.question} {tail}", self._tag("repeat"), kind="question"))
        elif name == CMD_SUBMIT and self.state == REVIEW:
            accepted()
            final = self.transcript
            digest = answer_sha256(final)
            elapsed = round(t - (self.started_at if self.started_at is not None else t), 3)
            self._set_state(SUBMITTED, out)
            out.append(Log("final_answer", {
                "text": final, "sha256": digest, "version": self.version,
                "elapsed_s": elapsed, "labels_heard": self.labels_heard, "edits": self.edits,
            }))
            out.append(Finish(final, digest, elapsed, self.labels_heard, self.edits))
            out.append(Say("Your answer has been submitted. Thank you.", self._tag("submitted")))
        elif name == CMD_START_AGAIN and self.state == REVIEW:
            accepted()
            self.edits += 1
            self.transcript = ""
            out.append(Log("transcript_discarded", {"version": self.version, "edits": self.edits}))
            self._begin_recording_prompt(MODE_FULL, out)
        elif name == CMD_CHANGE_LAST and self.state == REVIEW:
            accepted()
            self.edits += 1
            self._begin_recording_prompt(MODE_LAST_SENTENCE, out)
        else:
            out.append(Log("command_ignored", {"name": name, "source": source, "state": self.state}))
        return out

    def unrecognised(self, text: str, t: float) -> list:
        """Something was said that is not a command. Only nag during review,
        where the student is expected to be giving a command."""
        if self.state == REVIEW and text.strip():
            return [Say(f"Sorry, I did not catch that. {REVIEW_OPTIONS}", self._tag("unknown"))]
        return []

    def recording_done(self, text: str, t: float) -> list:
        out: list = []
        if self.state != ANSWERING:
            return out
        text = " ".join(text.split())
        if not text:
            out.append(Log("recording_empty", {"mode": self.mode}))
            if self.transcript:
                self._set_state(REVIEW, out)
                out.append(self._readback("I did not hear anything, so your answer is unchanged. You said: "))
            else:
                self._set_state(EXPLORING, out)
                out.append(Say("I did not hear an answer. When you are ready, say answer.", self._tag("empty")))
            return out
        if self.mode == MODE_LAST_SENTENCE and self.transcript:
            sentences = split_sentences(self.transcript)
            replaced = sentences[-1] if sentences else ""
            self.transcript = " ".join(sentences[:-1] + [text])
            cause = "change_last_sentence"
        else:
            replaced = None
            self.transcript = text
            cause = "answer" if self.version == 0 else "start_again"
        self.version += 1
        data = {"version": self.version, "cause": cause, "text": self.transcript, "heard": text}
        if replaced is not None:
            data["replaced_sentence"] = replaced
        out.append(Log("transcript_version", data))
        self._set_state(REVIEW, out)
        out.append(self._readback())
        return out
