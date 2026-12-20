"""Map one whole spoken utterance to a command, or to nothing (= dictation).

An utterance is a command only if ALL of it is the command: lower-cased,
punctuation stripped, "please" and "kolam" dropped, six words or fewer, and
matching the grammar exactly or closely (rapidfuzz ratio >= 85). So
"submit" is a command and "so I submit that R is six ohms" is dictation.

Phrases shorter than six letters ("done", "stop", "yes", "no", "time",
"help") must match exactly: at that length a ratio of 85 would let "one"
pass for "done" and "top" for "stop".
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from . import config

READ_QUESTION = "read_question"
LIST_PARTS = "list_parts"
START_ANSWER = "start_answer"
NEW_LINE = "new_line"
READ_BACK = "read_back"
CHANGE_LINE = "change_line"
DELETE_LINE = "delete_line"
START_AGAIN = "start_again"
DONE = "done"
SUBMIT = "submit"
TIME = "time"
HELP = "help"
LOUDER = "louder"
SOFTER = "softer"
SLOWER = "slower"
FASTER = "faster"
STOP = "stop"
YES = "yes"
NO = "no"

LAST = "last"          # line argument meaning "the last line"

# First phrase of each list is the canonical one (used by the --keys shortcuts).
PHRASES = {
    READ_QUESTION: ("read the question", "repeat question", "repeat the question", "read question",
                    "read the question again"),
    LIST_PARTS: ("list the parts", "list parts", "list all the parts", "what are the parts"),
    START_ANSWER: ("start answer", "answer", "start my answer", "start the answer", "begin answer"),
    NEW_LINE: ("new line", "next step", "next line"),
    READ_BACK: ("read back", "read my answer", "read it back", "read the answer", "read back my answer"),
    START_AGAIN: ("start again", "start over", "clear my answer"),
    DONE: ("done", "finish answer", "finish my answer", "finished", "finish", "i am done", "i'm done"),
    SUBMIT: ("submit", "submit answer", "submit my answer", "submit it", "summit"),
    TIME: ("time", "what is the time", "how much time", "time left", "how much time is left"),
    HELP: ("help", "what can i say"),
    LOUDER: ("louder", "speak louder"),
    SOFTER: ("softer", "quieter", "speak softer"),
    SLOWER: ("slower", "speak slower"),
    FASTER: ("faster", "speak faster"),
    STOP: ("stop", "stop talking", "be quiet"),
    YES: ("yes", "yeah", "yep", "correct", "that's right", "that is right"),
    NO: ("no", "nope", "cancel"),
}
# Line commands: N stands for a line number, said as a word, a digit or an ordinal.
LINE_TEMPLATES = {
    CHANGE_LINE: ("change line N", "change the last line", "change last line", "replace line N", "edit line N",
                  "change the N line"),
    DELETE_LINE: ("delete line N", "delete the last line", "delete last line", "remove line N",
                  "remove the last line", "delete the N line"),
}
DROP_WORDS = {"please", "kolam"}
MAX_WORDS = 6
EXACT_ONLY_BELOW = 6            # phrases shorter than this many letters never match fuzzily

_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
    "ninth": 9, "tenth": 10,
    # how a lone number word is often misheard
    "to": 2, "too": 2, "for": 4, "won": 1,
}


@dataclass(frozen=True)
class Command:
    name: str
    arg: object = None          # CHANGE_LINE / DELETE_LINE: a 1-based line number, or LAST


def normalise(text: str) -> str:
    """Lower case, punctuation stripped, 'please' and 'kolam' dropped."""
    words = re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()
    return " ".join(w for w in words if w not in DROP_WORDS)


def _matches(said: str, phrase: str) -> bool:
    if said == phrase:
        return True
    if len(phrase) < EXACT_ONLY_BELOW or len(said) < EXACT_ONLY_BELOW:
        return False
    return fuzz.ratio(said, phrase) >= config.COMMAND_FUZZY_RATIO


def _line_command(words: list[str]) -> Command | None:
    """'change line two', 'delete the last line', 'change the second line'..."""
    number, templated = None, []
    for position, word in enumerate(words):
        value = int(word) if word.isdigit() else _NUMBERS.get(word)
        # only a word right after "line", or an ordinal right before it, is the number
        after_line = position > 0 and _close(words[position - 1], "line")
        before_line = position + 1 < len(words) and _close(words[position + 1], "line")
        if value is not None and number is None and (after_line or before_line) and word != "last":
            number = value
            templated.append("N")
        else:
            templated.append(word)
    said = " ".join(templated)
    for name, templates in LINE_TEMPLATES.items():
        for template in templates:
            if ("N" in template.split()) != (number is not None):
                continue
            if _matches(said, template):
                return Command(name, number if number is not None else LAST)
    return None


def _close(word: str, target: str) -> bool:
    return word == target or fuzz.ratio(word, target) >= 75


def parse_command(text: str) -> Command | None:
    said = normalise(text)
    words = said.split()
    if not words or len(words) > MAX_WORDS:
        return None
    for name, phrases in PHRASES.items():       # exact first, so a near miss never beats a hit
        if said in phrases:
            return Command(name)
    line = _line_command(words)
    if line is not None:
        return line
    best_name, best_score = None, 0.0
    for name, phrases in PHRASES.items():
        for phrase in phrases:
            if len(phrase) < EXACT_ONLY_BELOW or len(said) < EXACT_ONLY_BELOW:
                continue
            score = fuzz.ratio(said, phrase)
            if score > best_score:
                best_name, best_score = name, score
    if best_name is not None and best_score >= config.COMMAND_FUZZY_RATIO:
        return Command(best_name)
    return None


def canonical_phrase(name: str) -> str:
    return PHRASES[name][0]
