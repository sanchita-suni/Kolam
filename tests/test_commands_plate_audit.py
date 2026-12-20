import csv
import hashlib
import json

import pytest

from conftest import SAMPLE_PLATE
from kolam import machine as m
from kolam.audit import RESULT_FIELDS, AuditLog, append_result
from kolam.commands import parse_command
from kolam.plate import PlateError, load_plate


@pytest.mark.parametrize("said,expected", [
    ("Answer.", m.CMD_ANSWER),
    (" answer ", m.CMD_ANSWER),
    ("Submit.", m.CMD_SUBMIT),
    ("Summit", m.CMD_SUBMIT),
    ("Start again.", m.CMD_START_AGAIN),
    ("start over", m.CMD_START_AGAIN),
    ("Change the last sentence.", m.CMD_CHANGE_LAST),
    ("change last sentence", m.CMD_CHANGE_LAST),
    ("Change the last sentance", m.CMD_CHANGE_LAST),
    ("Repeat the question.", m.CMD_REPEAT),
    ("repeat question", m.CMD_REPEAT),
    ("Repeat the question, please.", m.CMD_REPEAT),
])
def test_commands_are_recognised(said, expected):
    assert parse_command(said) == expected


@pytest.mark.parametrize("said", [
    "", "...", "Thank you.", "banana", "start", "the last sentence", "question",
    "I think the answer is that the lamps are in parallel",
    "so I will submit this once I have checked the second lamp again",
])
def test_non_commands_are_rejected(said):
    assert parse_command(said) is None


def test_sample_plate_loads():
    plate = load_plate(SAMPLE_PLATE)
    assert sorted(plate.labels) == list(range(1, 10))
    assert plate.question.endswith("?") and plate.answer_key
    assert plate.sha256 == hashlib.sha256(SAMPLE_PLATE.read_bytes()).hexdigest()


def test_plate_accepts_object_style_pads(tmp_path):
    data = {"question": {"text": "Q?"}, "answer_key": ["a"],
            "pads": {str(n): {"label": f"  pad   {n} "} for n in range(1, 10)}}
    path = tmp_path / "p.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    plate = load_plate(path)
    assert plate.question == "Q?" and plate.label(3) == "pad 3"


@pytest.mark.parametrize("mutate,needle", [
    (lambda d: d.pop("question"), "question"),
    (lambda d: d.pop("answer_key"), "answer_key"),
    (lambda d: d["pads"].pop("9"), '"9"'),
    (lambda d: d["pads"].update({"10": "x"}), "unexpected"),
    (lambda d: d["pads"].update({"4": ""}), "pad 4"),
    (lambda d: d["pads"].update({"4": 7}), "pad 4"),
])
def test_bad_plates_are_rejected_with_a_clear_message(tmp_path, mutate, needle):
    data = json.loads(SAMPLE_PLATE.read_text(encoding="utf-8"))
    mutate(data)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(PlateError, match=needle):
        load_plate(path)


def test_missing_plate_file(tmp_path):
    with pytest.raises(PlateError, match="not found"):
        load_plate(tmp_path / "nope.json")


def test_audit_log_is_append_only_jsonl(tmp_path):
    log = AuditLog(tmp_path / "s1", "s1")
    log.write("touch", pad=5)
    log.write("final_answer", text="héllo", sha256="x")
    log.close()
    again = AuditLog(tmp_path / "s1", "s1")       # reopening must not truncate
    again.write("extra")
    again.close()
    lines = (tmp_path / "s1" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert [r["event"] for r in records] == ["touch", "final_answer", "extra"]
    assert records[0]["pad"] == 5 and records[1]["text"] == "héllo"
    assert all(r["ts"].endswith("+00:00") and r["session"] == "s1" for r in records)
    assert [r["seq"] for r in records[:2]] == [1, 2]


def test_results_csv_gets_one_header_and_appends(tmp_path):
    path = tmp_path / "results.csv"
    for n in (1, 2):
        append_result(path, {"session_id": f"s{n}", "time_to_submit_s": 61.5, "labels_heard": 4, "edits": n})
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    assert [r["session_id"] for r in rows] == ["s1", "s2"]
    assert tuple(rows[0].keys()) == RESULT_FIELDS and rows[1]["edits"] == "2"
