"""Whole-utterance command grammar: exact, fuzzy, and what must stay dictation."""
import pytest

import conftest  # noqa: F401 - puts app/ on the path
from kolam import commands as c
from kolam.commands import Command, parse_command


@pytest.mark.parametrize("said,name", [
    ("Read the question.", c.READ_QUESTION), ("repeat question", c.READ_QUESTION),
    ("List the parts.", c.LIST_PARTS),
    ("Start answer.", c.START_ANSWER), (" answer ", c.START_ANSWER),
    ("New line.", c.NEW_LINE), ("next step", c.NEW_LINE),
    ("Read back.", c.READ_BACK), ("read my answer", c.READ_BACK),
    ("Start again.", c.START_AGAIN),
    ("Done.", c.DONE), ("finish answer", c.DONE),
    ("Submit.", c.SUBMIT),
    ("Time?", c.TIME), ("Help!", c.HELP), ("What can I say?", c.HELP),
    ("Louder", c.LOUDER), ("softer", c.SOFTER), ("Slower.", c.SLOWER), ("faster", c.FASTER),
    ("Stop.", c.STOP), ("Yes.", c.YES), ("No.", c.NO),
])
def test_exact_commands(said, name):
    assert parse_command(said) == Command(name)


@pytest.mark.parametrize("said,name", [
    ("Kolam, read the question please", c.READ_QUESTION),     # "please" and "kolam" are dropped
    ("Please submit.", c.SUBMIT),
    ("read the questions", c.READ_QUESTION),                   # close enough (ratio >= 85)
    ("list the part", c.LIST_PARTS),
    ("start answers", c.START_ANSWER),
    ("start a gain", c.START_AGAIN),
    ("finish answers", c.DONE),
    ("what can I says", c.HELP),
    ("Summit", c.SUBMIT),                                      # synonym list
])
def test_fuzzy_and_polite_commands(said, name):
    assert parse_command(said) == Command(name)


@pytest.mark.parametrize("said,expected", [
    ("Change line two.", Command(c.CHANGE_LINE, 2)),
    ("change line 3", Command(c.CHANGE_LINE, 3)),
    ("change line to", Command(c.CHANGE_LINE, 2)),             # "two" heard as "to"
    ("change the second line", Command(c.CHANGE_LINE, 2)),
    ("Change the last line.", Command(c.CHANGE_LINE, c.LAST)),
    ("Delete line one.", Command(c.DELETE_LINE, 1)),
    ("delete the last line", Command(c.DELETE_LINE, c.LAST)),
    ("remove line four", Command(c.DELETE_LINE, 4)),
])
def test_line_commands_carry_their_line(said, expected):
    assert parse_command(said) == expected


@pytest.mark.parametrize("said", [
    "", "...", "banana", "one", "top", "dime", "the last line", "line two",
    "so I submit that R is six ohms",                          # contains a command word: still dictation
    "I am done with the first part of this answer now",        # more than six words
    "R two plus R three is nine ohms",
    "the current is two amperes",
    "then we add R one",
])
def test_everything_else_is_not_a_command(said):
    assert parse_command(said) is None


def test_every_command_has_a_canonical_phrase_that_parses_back():
    for name in c.PHRASES:
        assert parse_command(c.canonical_phrase(name)) == Command(name)
