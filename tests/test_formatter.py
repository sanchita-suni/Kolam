"""The formatter changes notation and layout only. These tests pin the rules
and the safety net that enforces "nothing added, nothing removed"."""
import pytest

import conftest  # noqa: F401 - puts app/ on the path
from kolam import formatter as f
from kolam.formatter import Formatted, canon, check_no_additions, format_line, safe_format

EXAMPLE = ("So to find the total resistance of R two and R three we do R two into R three divided by "
           "R two plus R three and then add it with R one to get the total resistance of the circuit.")
EXAMPLE_FORMATTED = ("So to find the total resistance of R₂ and R₃ we do (R₂ × R₃) / (R₂ + R₃) and then add it "
                     "with R₁ to get the total resistance of the circuit.")


def test_the_worked_example():
    result = safe_format(EXAMPLE)
    assert result.text == EXAMPLE_FORMATTED
    assert result.ambiguous and not result.fallback
    assert "R 2 times R 3, all over, R 2 plus R 3" in result.speech


@pytest.mark.parametrize("said,written", [
    ("the answer is twelve", "The answer is 12."),
    ("it is two point five", "It is 2.5."),
    ("twenty five", "25."),
    ("one hundred and twenty", "120."),
    ("point five", "0.5."),
    ("pads two five", "Pads 2 5."),
])
def test_number_words_become_digits(said, written):
    assert safe_format(said).text == written


@pytest.mark.parametrize("said,written", [
    ("R one is here", "R₁ is here."),
    ("R1 is here", "R₁ is here."),
    ("r 1 is here", "R₁ is here."),
    ("V two and I three", "V₂ and I₃."),
    ("R twelve", "R₁₂."),
    ("R-two and R-three", "R₂ and R₃."),                       # how Whisper sometimes spells it
    ("R-2 is here", "R₂ is here."),
])
def test_capital_letter_then_number_is_a_subscript(said, written):
    assert safe_format(said).text == written


@pytest.mark.parametrize("said,written", [
    ("R one plus R two equals six ohms", "R₁ + R₂ = 6 Ω."),
    ("V equals I times R", "V = I × R."),
    ("V is equal to I multiplied by R", "V = I × R."),
    ("I equals V over R", "I = V / R."),
    ("six minus four equals two", "6 − 4 = 2."),
    ("power equals I squared R", "Power = I² R."),
    ("two cubed equals eight", "2³ = 8."),
    ("square root of sixteen is four", "√(16) is 4."),
    ("one by R equals one by R two plus one by R three", "1/R = 1/R₂ + 1/R₃."),
    ("therefore I equals two amps", "∴ I = 2 A."),
    ("the current is therefore two amps", "The current is therefore 2 A."),      # only line-leading
])
def test_operators(said, written):
    result = safe_format(said)
    assert result.text == written and not result.fallback


@pytest.mark.parametrize("said,written", [
    ("six ohms", "6 Ω."), ("one ohm", "1 Ω."), ("twelve volts", "12 V."), ("two amps", "2 A."),
    ("two amperes", "2 A."), ("three watts", "3 W."), ("R one ohms", "R₁ Ω."),
    ("we measure it in ohms", "We measure it in ohms."),        # no number or symbol before it
    ("the volts are shared", "The volts are shared."),
])
def test_units_only_after_a_number_or_symbol(said, written):
    assert safe_format(said).text == written


@pytest.mark.parametrize("said,written,ambiguous", [
    ("open bracket R two plus R three close bracket squared", "(R₂ + R₃)².", False),
    ("R two times R three all over R two plus R three", "(R₂ × R₃) / (R₂ + R₃).", False),
    ("A plus B the whole squared", "(A + B)².", False),
    ("two times open bracket three plus four close bracket", "2 × (3 + 4).", False),
])
def test_grouping_words(said, written, ambiguous):
    result = safe_format(said)
    assert (result.text, result.ambiguous, result.fallback) == (written, ambiguous, False)


@pytest.mark.parametrize("said,ambiguous", [
    ("R two into R three divided by R two plus R three", True),
    ("twelve divided by four plus two", True),
    ("twelve minus six divided by two", True),
    ("twelve volts divided by six ohms equals two amperes", False),             # no plus or minus
    ("R two times R three all over R two plus R three", False),                 # grouping was said
    ("open bracket R two plus R three close bracket divided by two", False),
    ("R one plus R two equals six", False),                                     # no division
])
def test_ambiguity_flag(said, ambiguous):
    assert safe_format(said).ambiguous is ambiguous


def test_ambiguous_grouping_stops_at_the_clause_boundary():
    result = safe_format("we do R two into R three divided by R two plus R three and then add R one")
    assert result.text == "We do (R₂ × R₃) / (R₂ + R₃) and then add R₁."


@pytest.mark.parametrize("said,written", [
    ("um the current is uh two amps", "The current is 2 A."),
    ("er, the the answer is six", "The answer is 6."),
    ("so then the lamp goes out", "So then the lamp goes out."),                # "so" and "then" stay
    ("well basically it is like a series circuit", "Well basically it is like a series circuit."),
    ("the first one is in series", "The first one is in series."),              # "one" is not a number here
    ("the current splits into two branches", "The current splits into 2 branches."),
    ("I think it is over there by the key", "I think it is over there by the key."),
    ("is it a parallel circuit?", "Is it a parallel circuit?"),
])
def test_plain_sentences_stay_as_written(said, written):
    result = safe_format(said)
    assert result.text == written and not result.fallback


def test_nothing_is_corrected_or_computed():
    # A wrong sum and a wrong unit are the student's: they are written as said.
    assert safe_format("two plus two equals five ohms").text == "2 + 2 = 5 Ω."
    assert safe_format("the resistence is six volts").text == "The resistence is 6 V."


def test_speech_has_no_raw_symbols():
    for said in (EXAMPLE, "one by R equals one by R two", "open bracket R two plus R three close bracket squared",
                 "square root of sixteen ohms", "therefore I equals minus two amps"):
        speech = safe_format(said).speech
        assert not set(speech) & set("×/=+−²³√Ω∴()₀₁₂₃₄₅₆₇₈₉"), speech


# ---------------------------------------------------------------- safety net
def test_canon_sees_through_notation_only():
    assert canon("R two into R three") == canon("R₂ × R₃") == ["r", "2", "times", "r", "3"]
    assert canon("six ohms") == canon("6 Ω")
    assert canon("um the the answer") == canon("The answer.")


@pytest.mark.parametrize("transcript,formatted", [
    ("R one plus R two", "R₁ + R₂ = 6 Ω."),                    # something added (a computed result)
    ("the total is six ohms", "The total is 6."),               # something removed
    ("R one plus R two", "R₂ + R₁."),                           # reordered
    ("the resistence is six", "The resistance is 6."),          # corrected
    ("two plus two equals five", "2 + 2 = 4."),                 # "fixed"
    ("the answer is six", "The answer is 6 Ω."),                # a unit hinted
])
def test_check_rejects_any_change_of_content(transcript, formatted):
    assert not check_no_additions(transcript, formatted)


def test_a_formatter_that_adds_something_falls_back_to_the_transcript():
    def helpful(transcript):                                    # a broken rule that completes the answer
        return Formatted(format_line(transcript).text.rstrip(".") + " = 6 Ω.", "")
    result = safe_format("R one plus R two", formatter=helpful)
    assert result.fallback and result.text == "R one plus R two" and "check failed" in result.reason


def test_a_formatter_that_crashes_falls_back_to_the_transcript():
    def broken(transcript):
        raise RuntimeError("boom")
    result = safe_format("R one plus R two", formatter=broken)
    assert result.fallback and result.text == "R one plus R two" and "boom" in result.reason


@pytest.mark.parametrize("said", [
    EXAMPLE, "um the the current is uh two amps", "one by R equals one by R two plus one by R three",
    "A plus B the whole squared", "square root of sixteen is four", "therefore, I equals V over R",
    "total is one hundred and twenty ohms minus twenty-five ohms", "it's about two point five watts, I think",
    "open bracket R two plus R three close bracket squared", "R1 plus R2 equals 6 ohms",
])
def test_every_rule_passes_its_own_check(said):
    result = safe_format(said)
    assert not result.fallback
    assert check_no_additions(said, result.text)


def test_formatter_is_deterministic_and_versioned():
    assert safe_format(EXAMPLE) == safe_format(EXAMPLE)
    assert f.FORMATTER_VERSION.count(".") == 2
