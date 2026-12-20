import csv
import hashlib
import json

import pytest

from conftest import SAMPLE_PLATE
from kolam.audit import RESULT_FIELDS, AuditLog, append_result
from kolam.plate import PlateError, load_plate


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


def test_results_csv_with_old_columns_is_set_aside_not_rewritten(tmp_path):
    path = tmp_path / "results.csv"
    old = "session_id,submitted_at_utc,plate,time_to_submit_s,labels_heard,edits,answer_sha256\ns0,,,1,2,3,abc\n"
    path.write_text(old, encoding="utf-8")
    append_result(path, {"session_id": "s1", "answer_formatted": "R₁ = 4 Ω.", "answer_transcript": "R one equals four ohms"})
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    assert [r["session_id"] for r in rows] == ["s1"] and rows[0]["answer_formatted"] == "R₁ = 4 Ω."
    kept = [f for f in tmp_path.iterdir() if f.name.startswith("results-before-")]
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == old
