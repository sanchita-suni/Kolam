"""The voice-controlled exam flow: commands, dictation, confirms, lines."""
import pytest

import conftest  # noqa: F401 - puts app/ on the path
from kolam import machine as m
from kolam.formatter import FORMATTER_VERSION, Formatted, format_line, safe_format

LABELS = {n: f"part {n}" for n in range(1, 10)}
AMBIGUOUS = "R two into R three divided by R two plus R three"


class Session:
    """Drives a machine and keeps what it said and logged."""

    def __init__(self, **kwargs):
        self.mc = m.ExamMachine("What is the total resistance?", LABELS, **kwargs)
        self.t = 0.0
        self.actions = []
        self.last = self.mc.start(self.t)
        self.actions += self.last

    def say(self, text, dt=2.0):
        self.t += dt
        self.last = self.mc.utterance(text, self.t)
        self.actions += self.last
        return self

    def touch(self, pad):
        self.t += 1.0
        self.last = self.mc.gesture("double_tap", pad, self.t)
        self.actions += self.last
        return self

    @property
    def spoken(self):
        return " ".join(a.text for a in self.last if isinstance(a, m.Say))

    @property
    def earcons(self):
        return [a.name for a in self.last if isinstance(a, m.Earcon)]

    def logs(self, event, actions=None):
        return [a.data for a in (self.actions if actions is None else actions)
                if isinstance(a, m.Log) and a.event == event]

    @property
    def formatted(self):
        return [line.formatted for line in self.mc.lines]


def answering(*lines):
    s = Session().say("start answer")
    for n, line in enumerate(lines):
        if n:
            s.say("new line")
        s.say(line)
    return s


# ------------------------------------------------------------------ the flow
def test_start_reads_the_question_then_exploring():
    s = Session()
    assert s.mc.state == m.QUESTION and "What is the total resistance?" in s.spoken
    tag = next(a.tag for a in s.last if isinstance(a, m.Say))
    s.mc.speech_finished(tag, True, 5.0)
    assert s.mc.state == m.EXPLORING


def test_full_session_question_to_submitted():
    s = Session()
    s.touch(5).say("list the parts").say("start answer")
    assert s.mc.state == m.ANSWERING
    s.say("R two and R three are in parallel").say("new line").say("the total is six ohms")
    assert s.formatted == ["R₂ and R₃ are in parallel.", "The total is 6 Ω."]
    s.say("done")
    assert s.mc.state == m.REVIEW
    assert "Line 1: R 2 and R 3 are in parallel." in s.spoken and s.spoken.endswith(m.REVIEW_OPTIONS)
    s.say("submit")
    assert s.mc.state == m.REVIEW and s.spoken == m.CONFIRM_SUBMIT
    s.say("yes")
    assert s.mc.state == m.SUBMITTED
    finish = next(a for a in s.last if isinstance(a, m.Finish))
    assert finish.lines == ({"transcript": "R two and R three are in parallel",
                             "formatted": "R₂ and R₃ are in parallel."},
                            {"transcript": "the total is six ohms", "formatted": "The total is 6 Ω."})
    assert finish.sha256 == m.answer_sha256(list(finish.lines)) and finish.labels_heard == 1
    states = [(d["from"], d["to"]) for d in s.logs("state")]
    assert states == [(None, m.QUESTION), (m.QUESTION, m.EXPLORING), (m.EXPLORING, m.ANSWERING),
                      (m.ANSWERING, m.REVIEW), (m.REVIEW, m.SUBMITTED)]


def test_pads_speak_in_every_state():
    s = Session()
    for step in ("start answer", "the total is six ohms", "done", "submit", "yes"):
        s.touch(4)
        assert s.spoken == "part 4"
        s.say(step)
    assert s.mc.state == m.SUBMITTED
    assert s.touch(9).spoken == "part 9" and s.mc.labels_heard == 6


def test_list_the_parts_gives_every_part_with_its_position():
    s = Session().say("list the parts")
    assert s.spoken.startswith("Top left: part 7. Top middle: part 8. Top right: part 9. Middle left: part 4.")
    assert s.spoken.endswith("Bottom left: part 1. Bottom middle: part 2. Bottom right: part 3.")
    assert s.earcons == ["ok"]


# ------------------------------------------------------ command or dictation
def test_unknown_utterance_outside_answering_gets_the_help_hint_and_low_tone():
    for prepare in ((), ("start answer", "the total is six ohms", "done")):
        s = Session()
        for step in prepare:
            s.say(step)
        state = s.mc.state
        s.say("what on earth is this thing")
        assert s.spoken == "Sorry, I didn't catch that. Say help to hear what you can say."
        assert s.earcons == ["low"] and s.mc.state == state and len(s.mc.lines) == len(prepare[1:2])


def test_nothing_heard_plays_the_low_tone_and_changes_nothing():
    s = answering("the total is six ohms").say("")
    assert s.earcons == ["low"] and s.spoken == "" and len(s.mc.lines) == 1


def test_long_utterance_with_a_command_word_is_dictation_when_answering():
    s = answering("so I submit that R is six ohms")
    assert s.mc.state == m.ANSWERING and s.mc.pending is None
    assert s.mc.lines[0].transcript == "so I submit that R is six ohms"
    assert s.formatted == ["So I submit that R is 6 Ω."]
    s.say("and then I am done with the first part I think")
    assert s.mc.state == m.ANSWERING and len(s.mc.lines) == 1          # continued the same line


def test_transcript_is_kept_word_for_word_next_to_the_formatted_line():
    said = "um so the the current is twelve volts divided by six ohms equals two amperes"
    s = answering(said)
    line = s.mc.lines[0]
    assert line.transcript == said                                       # untouched, fillers and all
    assert line.formatted == "So the current is 12 V / 6 Ω = 2 A."
    log = s.logs("answer_line")[-1]
    assert (log["transcript"], log["formatted"], log["formatter_version"]) == (said, line.formatted, FORMATTER_VERSION)


def test_talks_continue_the_line_until_new_line():
    s = Session().say("start answer").say("the total is").say("six ohms")
    assert s.formatted == ["The total is 6 Ω."]
    s.say("next step").say("the current is two amps")
    assert s.formatted == ["The total is 6 Ω.", "The current is 2 A."]


def test_new_line_cue_inside_dictation_splits_lines():
    s = Session().say("start answer").say("the total is six ohms, new line, the current is two amps next step")
    assert s.formatted == ["The total is 6 Ω.", "The current is 2 A."]
    assert "Line 1:" in s.spoken and "Line 2:" in s.spoken
    s.say("power is twelve watts")
    assert len(s.mc.lines) == 3                                          # the trailing cue closed line 2


def test_dictation_is_read_back_as_maths_speech():
    s = answering("V equals I times R")
    assert s.spoken == "Line 1: V equals I times R."


def test_yes_or_no_with_nothing_pending_is_dictation_when_answering():
    s = answering("is the lamp lit").say("new line").say("yes")
    assert [line.transcript for line in s.mc.lines] == ["is the lamp lit", "yes"]


def test_commands_not_valid_in_the_state_are_refused():
    s = Session().say("submit")
    assert s.earcons == ["low"] and "start answer" in s.spoken and s.mc.state == m.QUESTION
    s = answering("the total is six ohms").say("submit")
    assert s.earcons == ["low"] and s.spoken.startswith("Say done first") and s.mc.state == m.ANSWERING
    s = Session().say("start answer").say("done")
    assert s.mc.state == m.ANSWERING and "not said an answer yet" in s.spoken


# ------------------------------------------------------------------ confirms
@pytest.mark.parametrize("reply", ["no", "cancel", "wait, not yet", "yes please submit it right now thanks", "submit"])
def test_anything_but_yes_cancels_submit(reply):
    s = answering("the total is six ohms").say("done").say("submit").say(reply)
    assert s.mc.state == m.REVIEW and s.mc.pending is None
    assert s.spoken == m.CANCELLED and len(s.mc.lines) == 1
    assert s.logs("confirm")[-1]["confirmed"] is False
    assert not any(isinstance(a, m.Finish) for a in s.actions)


@pytest.mark.parametrize("reply", ["yes", "Yes.", "yeah", "yes please"])
def test_yes_confirms_submit(reply):
    s = answering("the total is six ohms").say("done").say("submit").say(reply)
    assert s.mc.state == m.SUBMITTED and s.logs("confirm")[-1]["confirmed"] is True


def test_start_again_needs_yes_and_no_keeps_the_answer():
    s = answering("the total is six ohms", "the current is two amps").say("start again")
    assert "Say yes to clear it" in s.spoken and len(s.mc.lines) == 2
    s.say("no")
    assert len(s.mc.lines) == 2 and s.spoken == m.CANCELLED
    s.say("start again").say("yes")
    assert s.mc.lines == [] and s.mc.state == m.ANSWERING and s.mc.edits == 1
    assert len(s.logs("answer_cleared")[0]["lines"]) == 2               # what was cleared stays in the log


def test_delete_line_needs_yes_and_cancel_works():
    s = answering("line a", "line b", "line c").say("delete line two")
    assert s.spoken == "Delete line 2? Say yes to delete it, or no to keep it."
    s.say("no")
    assert len(s.mc.lines) == 3
    s.say("delete line two").say("yes")
    assert [line.transcript for line in s.mc.lines] == ["line a", "line c"] and s.mc.edits == 1
    assert s.logs("line_deleted")[0]["transcript"] == "line b"
    s.say("delete the last line").say("yes")
    assert [line.transcript for line in s.mc.lines] == ["line a"]


def test_a_pending_confirm_never_swallows_dictation_into_the_answer():
    s = answering("the total is six ohms").say("start again").say("the current is two amps")
    assert [line.transcript for line in s.mc.lines] == ["the total is six ohms"] and s.spoken == m.CANCELLED


# -------------------------------------------------------------- editing lines
def test_change_line_replaces_it_with_the_next_talk_and_reads_it_back():
    s = answering("the total is five ohms", "the current is two amps").say("change line one")
    assert s.spoken == "Say the new line 1." and s.mc.waiting_for == "new line 1"
    s.say("the total is six ohms")
    assert s.formatted == ["The total is 6 Ω.", "The current is 2 A."]
    assert s.spoken == "Line 1: the total is 6 ohms." and s.mc.edits == 1
    assert s.logs("line_replaced")[0]["old_transcript"] == "the total is five ohms"


def test_change_the_last_line_works_in_review_and_stays_in_review():
    s = answering("the total is five ohms").say("done").say("change the last line").say("the total is six ohms")
    assert s.mc.state == m.REVIEW and s.formatted == ["The total is 6 Ω."]
    assert s.spoken == f"Line 1: the total is 6 ohms. {m.REVIEW_OPTIONS}"


def test_change_or_delete_a_line_that_does_not_exist():
    s = answering("the total is six ohms").say("change line four")
    assert s.spoken == "There is no line 4. Your answer has 1 line." and s.mc.change_target is None
    s = Session().say("start answer").say("delete the last line")
    assert "There is no that line" not in s.spoken and "no lines" in s.spoken and s.mc.pending is None


def test_a_passive_command_keeps_the_change_waiting_and_another_cancels_it():
    s = answering("the total is five ohms").say("change line one").say("read the question")
    assert s.mc.change_target == 0
    s.say("the total is six ohms")
    assert s.formatted == ["The total is 6 Ω."]
    s.say("change line one").say("new line")
    assert s.mc.change_target is None and s.logs("change_cancelled")


def test_read_back_reads_every_line():
    s = answering("V equals I times R", "the current is two amps").say("read back")
    assert s.spoken == "Your answer has 2 lines. Line 1: V equals I times R. Line 2: the current is 2 amps."


def test_back_to_answering_from_review_adds_a_new_line():
    s = answering("the total is six ohms").say("done").say("start answer")
    assert s.mc.state == m.ANSWERING
    s.say("the current is two amps")
    assert len(s.mc.lines) == 2


def test_nothing_changes_after_submission():
    s = answering("the total is six ohms").say("done").say("submit").say("yes")
    for attempt in ("start answer", "change line one", "delete line one", "start again", "submit", "more words"):
        s.say(attempt)
        assert s.mc.state == m.SUBMITTED and s.formatted == ["The total is 6 Ω."] and s.mc.pending is None
    assert "Line 1" in s.say("read back").spoken


# ------------------------------------------------------------------ ambiguity
def test_ambiguous_line_is_asked_about_and_yes_is_logged():
    s = answering(AMBIGUOUS)
    assert s.formatted == ["(R₂ × R₃) / (R₂ + R₃)."] and s.mc.lines[0].ambiguous
    assert s.spoken == ("Line 1. I wrote: R 2 times R 3, all over, R 2 plus R 3. "
                        "Is that right? Say yes, or say the line again.")
    s.say("yes")
    assert s.mc.lines[0].confirmed is True and len(s.mc.lines) == 1
    assert s.logs("ambiguity_answer")[-1] == {"line": 1, "answer": "yes", "confirmed": True,
                                              "formatted": "(R₂ × R₃) / (R₂ + R₃)."}


def test_saying_the_line_again_replaces_the_ambiguous_line():
    s = answering(AMBIGUOUS).say("R two times R three all over R two plus R three")
    assert len(s.mc.lines) == 1 and not s.mc.lines[0].ambiguous
    assert s.mc.lines[0].transcript == "R two times R three all over R two plus R three"
    assert s.logs("ambiguity_answer")[-1]["confirmed"] is False


def test_no_to_an_ambiguous_line_asks_for_it_again():
    s = answering(AMBIGUOUS).say("no")
    assert s.spoken == "Say line 1 again." and s.mc.change_target == 0
    s.say("R two times R three all over R two plus R three")
    assert s.formatted == ["(R₂ × R₃) / (R₂ + R₃)."] and not s.mc.lines[0].ambiguous


def test_unanswered_ambiguity_is_recorded_in_the_final_answer():
    s = answering(AMBIGUOUS).say("done").say("submit").say("yes")
    final = s.logs("final_answer")[0]
    assert final["ambiguous_lines"] == [{"line": 1, "confirmed": None}]
    assert final["formatter_version"] == FORMATTER_VERSION


# ----------------------------------------------------------------- safety net
def test_a_failed_check_keeps_the_transcript_and_logs_it():
    def helpful(transcript):                    # a broken rule that completes the student's answer
        return Formatted(format_line(transcript).text.rstrip(".") + " = 6 Ω.", "")
    s = Session(formatter=lambda text: safe_format(text, formatter=helpful))
    s.say("start answer").say("R one plus R two")
    line = s.mc.lines[0]
    assert line.fallback and line.formatted == line.transcript == "R one plus R two"
    assert s.logs("formatter_fallback")[0]["reason"] == "no-additions check failed"
    assert s.logs("answer_line")[0]["fallback"] is True


# ------------------------------------------------------------- hash, time, help
def test_hash_covers_transcript_and_formatted():
    base = [{"transcript": "six ohms", "formatted": "6 Ω."}]
    assert m.answer_sha256(base) == m.answer_sha256([dict(base[0])])
    assert m.answer_sha256(base) != m.answer_sha256([{"transcript": "six ohms", "formatted": "6 Ω"}])
    assert m.answer_sha256(base) != m.answer_sha256([{"transcript": "six ohm", "formatted": "6 Ω."}])
    assert m.answer_sha256(base) != m.answer_sha256(base + base)


def test_time_says_elapsed_and_remaining_when_there_is_a_limit():
    s = Session().say("time", dt=95)
    assert s.spoken == "You have used 1 minute 35 seconds."
    s = Session(time_limit_s=600).say("time", dt=95)
    assert s.spoken == "You have used 1 minute 35 seconds. You have 8 minutes 25 seconds left."
    s = Session(time_limit_s=60).say("time", dt=95)
    assert s.spoken.endswith("The time limit has passed.")


def test_help_lists_what_is_valid_in_the_current_state():
    s = Session().say("help")
    assert "start answer" in s.spoken and "submit" not in s.spoken and "new line" not in s.spoken
    s = Session().say("start answer").say("what can I say")
    assert "new line" in s.spoken and "done" in s.spoken and "submit" not in s.spoken
    s = answering("the total is six ohms").say("done").say("help")
    assert "submit" in s.spoken and "change line and its number" in s.spoken


def test_volume_rate_and_stop_actions():
    s = Session()
    assert m.Adjust("volume", 1) in s.say("louder").last and m.Adjust("volume", -1) in s.say("softer").last
    assert m.Adjust("rate", 1) in s.say("faster").last and m.Adjust("rate", -1) in s.say("slower").last
    s.say("stop")
    assert m.StopSpeech() in s.last and s.spoken == "" and s.earcons == ["ok"]


def test_every_recognised_command_is_logged_with_what_was_heard():
    s = Session().say("Kolam, list the parts please")
    assert s.logs("command")[0]["name"] == "list_parts" and s.logs("command")[0]["text"] == "Kolam, list the parts please"
