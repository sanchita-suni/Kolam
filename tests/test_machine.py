"""Exam state machine: every transition, the counters and the final hash."""
import hashlib

import pytest

from kolam import machine as m
from kolam.machine import (
    ANSWERING, EXPLORING, QUESTION, REVIEW, SUBMITTED,
    Beep, ExamMachine, Finish, Log, Say, StartRecording, StopRecording,
)

LABELS = {n: f"label {n}" for n in range(1, 10)}
Q = "What does the switch do?"


def new():
    return ExamMachine(Q, LABELS)


def of(actions, cls):
    return [a for a in actions if isinstance(a, cls)]


def one(actions, cls):
    found = of(actions, cls)
    assert len(found) == 1, f"expected one {cls.__name__}, got {actions}"
    return found[0]


def logs(actions, event):
    return [a for a in actions if isinstance(a, Log) and a.event == event]


def to_exploring(mc, t=0.0):
    say = one(mc.start(t), Say)
    mc.speech_finished(say.tag, True, t + 5)
    assert mc.state == EXPLORING
    return mc


def to_recording(mc, t=10.0, via="space"):
    acts = mc.space(t) if via == "space" else mc.command(m.CMD_ANSWER, t)
    prompt = one(acts, Say)
    acts = mc.speech_finished(prompt.tag, True, t + 1)
    assert (mc.state, mc.phase) == (ANSWERING, "recording")
    return acts


def to_review(mc, text="The switch opens the circuit. The lamp goes off.", t=10.0):
    to_recording(mc, t)
    mc.space(t + 5)
    acts = mc.recording_done(text, t + 6)
    assert mc.state == REVIEW
    return acts


# ------------------------------------------------------------ question phase
def test_start_speaks_the_question_from_the_plate():
    mc = new()
    acts = mc.start(100.0)
    say = one(acts, Say)
    assert mc.state == QUESTION and say.kind == "question" and Q in say.text


def test_question_finishing_moves_to_exploring():
    mc = to_exploring(new())
    assert mc.state == EXPLORING


def test_stale_speech_tag_does_nothing():
    mc = new()
    mc.start(0.0)
    assert mc.speech_finished("question#999", True, 1.0) == []
    assert mc.state == QUESTION


def test_gesture_during_question_starts_exploring_and_speaks_label():
    mc = new()
    mc.start(0.0)
    say = one(mc.gesture("double_tap", 5, 1.0), Say)
    assert mc.state == EXPLORING
    assert (say.kind, say.pad, say.text) == ("label", 5, "label 5")
    assert mc.labels_heard == 1


# ---------------------------------------------------------------- exploring
def test_each_gesture_speaks_its_label_and_is_counted():
    mc = to_exploring(new())
    for n, pad in enumerate((1, 9, 9, 4), start=1):
        say = one(mc.gesture("hold", pad, 6.0 + n), Say)
        assert say.text == LABELS[pad] and mc.labels_heard == n
    assert mc.last_pad == 4


def test_repeat_question_while_exploring():
    mc = to_exploring(new())
    say = one(mc.command(m.CMD_REPEAT, 7.0), Say)
    assert Q in say.text and mc.state == EXPLORING


@pytest.mark.parametrize("via", ["space", "voice"])
def test_answer_trigger_prompts_then_beeps_then_records(via):
    mc = to_exploring(new())
    acts = mc.space(10.0) if via == "space" else mc.command(m.CMD_ANSWER, 10.0)
    assert (mc.state, mc.phase) == (ANSWERING, "prompt")
    prompt = one(acts, Say)
    assert of(acts, StartRecording) == []           # not until the prompt has finished
    acts = mc.speech_finished(prompt.tag, True, 11.0)
    assert [type(a) for a in acts if not isinstance(a, Log)] == [Beep, StartRecording]
    assert one(acts, StartRecording).mode == m.MODE_FULL


def test_review_commands_are_ignored_while_exploring():
    mc = to_exploring(new())
    for cmd in (m.CMD_SUBMIT, m.CMD_START_AGAIN, m.CMD_CHANGE_LAST):
        acts = mc.command(cmd, 7.0)
        assert mc.state == EXPLORING and logs(acts, "command_ignored") and not of(acts, Say)


def test_chatter_while_exploring_gets_no_reply():
    mc = to_exploring(new())
    assert mc.unrecognised("hmm where is the lamp", 7.0) == []


# ---------------------------------------------------------------- answering
def test_gestures_are_ignored_while_answering():
    mc = to_exploring(new())
    to_recording(mc)
    acts = mc.gesture("hold", 3, 12.0)
    assert of(acts, Say) == [] and logs(acts, "gesture_ignored") and mc.labels_heard == 0


def test_space_stops_recording_exactly_once():
    mc = to_exploring(new())
    to_recording(mc)
    assert of(mc.space(15.0), StopRecording)
    assert mc.phase == "transcribing"
    assert mc.space(15.1) == []


def test_space_during_the_prompt_does_nothing():
    mc = to_exploring(new())
    mc.space(10.0)
    assert mc.space(10.2) == [] and mc.phase == "prompt"


def test_recorder_stopping_on_silence_moves_to_transcribing():
    mc = to_exploring(new())
    to_recording(mc)
    mc.recording_ended(20.0)
    assert (mc.state, mc.phase) == (ANSWERING, "transcribing")


def test_transcript_is_kept_word_for_word_and_read_back():
    mc = to_exploring(new())
    text = "um the the switch it opens the circuit"
    acts = to_review(mc, text)
    assert mc.transcript == text and mc.version == 1
    ver = one(logs(acts, "transcript_version"), Log)
    assert ver.data["text"] == text and ver.data["cause"] == "answer"
    say = one(acts, Say)
    assert say.kind == "readback" and text in say.text


def test_empty_first_recording_returns_to_exploring():
    mc = to_exploring(new())
    to_recording(mc)
    mc.space(12.0)
    acts = mc.recording_done("   ", 13.0)
    assert mc.state == EXPLORING and mc.version == 0 and one(acts, Say)


# ------------------------------------------------------------------- review
def test_labels_can_still_be_heard_during_review():
    mc = to_exploring(new())
    to_review(mc)
    say = one(mc.gesture("hold", 2, 30.0), Say)
    assert say.text == "label 2" and mc.state == REVIEW and mc.labels_heard == 1


def test_repeat_question_during_review_keeps_the_answer():
    mc = to_exploring(new())
    to_review(mc)
    say = one(mc.command(m.CMD_REPEAT, 30.0), Say)
    assert Q in say.text and mc.state == REVIEW and mc.transcript and mc.edits == 0


def test_start_again_discards_and_rerecords():
    mc = to_exploring(new())
    to_review(mc, "first try")
    acts = mc.command(m.CMD_START_AGAIN, 30.0)
    assert (mc.state, mc.phase, mc.transcript, mc.edits) == (ANSWERING, "prompt", "", 1)
    mc.speech_finished(one(acts, Say).tag, True, 31.0)
    acts = mc.recording_done("second try", 40.0)
    assert mc.transcript == "second try" and mc.version == 2
    assert one(logs(acts, "transcript_version"), Log).data["cause"] == "start_again"


def test_change_the_last_sentence_replaces_only_the_last_sentence():
    mc = to_exploring(new())
    to_review(mc, "The lamps are in series. Lamp two goes off.")
    acts = mc.command(m.CMD_CHANGE_LAST, 30.0)
    assert mc.edits == 1 and mc.mode == m.MODE_LAST_SENTENCE
    acts = mc.speech_finished(one(acts, Say).tag, True, 31.0)
    assert one(acts, StartRecording).mode == m.MODE_LAST_SENTENCE
    acts = mc.recording_done("Lamp two stays on.", 40.0)
    assert mc.transcript == "The lamps are in series. Lamp two stays on."
    ver = one(logs(acts, "transcript_version"), Log)
    assert ver.data["replaced_sentence"] == "Lamp two goes off."
    assert ver.data["heard"] == "Lamp two stays on." and ver.data["version"] == 2


def test_change_last_sentence_of_a_one_sentence_answer_replaces_it():
    mc = to_exploring(new())
    to_review(mc, "no punctuation at all here")
    acts = mc.command(m.CMD_CHANGE_LAST, 30.0)
    mc.speech_finished(one(acts, Say).tag, True, 31.0)
    mc.recording_done("a new one", 40.0)
    assert mc.transcript == "a new one"


def test_empty_rerecording_keeps_the_previous_answer():
    mc = to_exploring(new())
    to_review(mc, "One. Two.")
    acts = mc.command(m.CMD_CHANGE_LAST, 30.0)
    mc.speech_finished(one(acts, Say).tag, True, 31.0)
    acts = mc.recording_done("", 40.0)
    assert (mc.state, mc.transcript, mc.version) == (REVIEW, "One. Two.", 1)
    assert "One. Two." in one(acts, Say).text


def test_unknown_words_during_review_get_a_reprompt():
    mc = to_exploring(new())
    to_review(mc)
    assert "submit" in one(mc.unrecognised("banana", 30.0), Say).text
    assert mc.state == REVIEW


def test_answer_command_is_ignored_during_review():
    mc = to_exploring(new())
    to_review(mc)
    mc.command(m.CMD_ANSWER, 30.0)
    assert mc.state == REVIEW
    assert mc.space(30.0) == []


# ------------------------------------------------------------------- submit
def test_submit_reports_hash_time_labels_and_edits():
    mc = new()
    mc.start(100.0)
    mc.gesture("double_tap", 5, 102.0)
    mc.gesture("hold", 6, 104.0)
    to_review(mc, "Wrong answer.", t=110.0)
    acts = mc.command(m.CMD_START_AGAIN, 120.0)
    mc.speech_finished(one(acts, Say).tag, True, 121.0)
    mc.recording_done("In parallel. Lamp two goes off.", 130.0)
    acts = mc.command(m.CMD_CHANGE_LAST, 131.0)
    mc.speech_finished(one(acts, Say).tag, True, 132.0)
    mc.recording_done("Lamp two stays lit.", 140.0)
    acts = mc.command(m.CMD_SUBMIT, 163.5)
    fin = one(acts, Finish)
    final = "In parallel. Lamp two stays lit."
    assert mc.state == SUBMITTED
    assert fin.final_answer == final
    assert fin.sha256 == hashlib.sha256(final.encode("utf-8")).hexdigest()
    assert (fin.elapsed_s, fin.labels_heard, fin.edits) == (63.5, 2, 2)
    log = one(logs(acts, "final_answer"), Log)
    assert log.data["sha256"] == fin.sha256 and log.data["text"] == final and log.data["version"] == 3


def test_nothing_happens_after_submit():
    mc = to_exploring(new())
    to_review(mc)
    mc.command(m.CMD_SUBMIT, 50.0)
    assert of(mc.gesture("hold", 1, 51.0), Say) == []
    assert mc.space(51.0) == []
    for cmd in (m.CMD_SUBMIT, m.CMD_START_AGAIN, m.CMD_CHANGE_LAST, m.CMD_REPEAT, m.CMD_ANSWER):
        acts = mc.command(cmd, 52.0)
        assert not of(acts, Say) and not of(acts, Finish)
    assert mc.recording_done("late text", 53.0) == []
    assert mc.state == SUBMITTED


def test_submit_is_impossible_without_an_answer():
    mc = to_exploring(new())
    assert of(mc.command(m.CMD_SUBMIT, 9.0), Finish) == []
    to_recording(mc)
    assert of(mc.command(m.CMD_SUBMIT, 12.0), Finish) == []


def test_every_state_change_is_logged_in_order():
    mc2 = new()
    all_acts = mc2.start(0.0)
    all_acts += mc2.speech_finished(one(all_acts, Say).tag, True, 5.0)
    a = mc2.space(10.0); all_acts += a
    all_acts += mc2.speech_finished(one(a, Say).tag, True, 11.0)
    all_acts += mc2.space(15.0)
    all_acts += mc2.recording_done("Done.", 16.0)
    all_acts += mc2.command(m.CMD_SUBMIT, 20.0)
    path = [(a.data["to"], a.data["phase"]) for a in all_acts if isinstance(a, Log) and a.event == "state"]
    assert path == [
        (QUESTION, ""), (EXPLORING, ""), (ANSWERING, "prompt"), (ANSWERING, "recording"),
        (ANSWERING, "transcribing"), (REVIEW, ""), (SUBMITTED, ""),
    ]


def test_split_sentences():
    assert m.split_sentences("One. Two? Three!") == ["One.", "Two?", "Three!"]
    assert m.split_sentences("3.5 volts is enough") == ["3.5 volts is enough"]
    assert m.split_sentences("  ") == []
