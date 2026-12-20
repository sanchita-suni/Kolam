"""Map a short spoken utterance to a command name.

Commands are matched only on short utterances, so that a student thinking
aloud ("the answer must be the switch...") does not trigger anything.
"""
from __future__ import annotations

import difflib
import re

from .machine import CMD_ANSWER, CMD_CHANGE_LAST, CMD_REPEAT, CMD_START_AGAIN, CMD_SUBMIT

# Canonical phrase first, then accepted variants and common mis-hearings.
PHRASES = {
    CMD_ANSWER: ("answer", "answer now", "i want to answer", "ready to answer"),
    CMD_SUBMIT: ("submit", "submit it", "submit answer", "submit my answer", "summit", "submitted"),
    CMD_START_AGAIN: ("start again", "start over", "start it again"),
    CMD_CHANGE_LAST: (
        "change the last sentence", "change last sentence", "change my last sentence",
        "change the last sentences", "change the last sentence please",
    ),
    CMD_REPEAT: (
        "repeat the question", "repeat question", "repeat the question please",
        "repeat that question", "read the question again",
    ),
}
MAX_COMMAND_WORDS = 6
FUZZY_CUTOFF = 0.84


def normalise(text: str) -> str:
    return " ".join(re.sub(r"[^a-z' ]+", " ", text.lower()).split())


def parse_command(text: str) -> str | None:
    said = normalise(text)
    if not said or len(said.split()) > MAX_COMMAND_WORDS:
        return None
    for name, phrases in PHRASES.items():
        if said in phrases:
            return name
    best_name, best_score = None, 0.0
    for name, phrases in PHRASES.items():
        for phrase in phrases:
            if phrase.split()[0] != said.split()[0]:
                continue        # a near miss must at least start with the same word
            score = difflib.SequenceMatcher(None, said, phrase).ratio()
            if score > best_score:
                best_name, best_score = name, score
    return best_name if best_score >= FUZZY_CUTOFF else None
