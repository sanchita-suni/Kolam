"""Load a plate description (question, answer key, pad labels) from JSON.

Nothing about a plate is hardcoded in the app; everything spoken comes from
the file. The loader is tolerant about two spellings of a pad entry:

    "pads": {"1": "Battery, positive terminal", ...}
    "pads": {"1": {"label": "Battery, positive terminal"}, ...}
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

PAD_IDS = tuple(range(1, 10))
_LABEL_KEYS = ("label", "spoken_label", "spoken", "speech", "text", "name")
_QUESTION_KEYS = ("text", "spoken", "question", "prompt")


class PlateError(ValueError):
    pass


@dataclass(frozen=True)
class Plate:
    path: str
    sha256: str
    title: str
    question: str
    answer_key: object
    labels: dict  # int pad id (1..9) -> spoken label

    def label(self, pad: int) -> str:
        return self.labels[pad]


def _text(value, keys, what: str) -> str:
    if isinstance(value, str):
        text = value
    elif isinstance(value, dict):
        for key in keys:
            if isinstance(value.get(key), str):
                text = value[key]
                break
        else:
            raise PlateError(f"{what}: expected a string or an object with one of {keys}")
    else:
        raise PlateError(f"{what}: expected a string, got {type(value).__name__}")
    text = " ".join(text.split())
    if not text:
        raise PlateError(f"{what}: is empty")
    return text


def load_plate(path) -> Plate:
    path = Path(path)
    if not path.is_file():
        raise PlateError(f"plate file not found: {path}")
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PlateError(f"{path}: not valid UTF-8 JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise PlateError(f"{path}: top level must be an object")
    for key in ("question", "answer_key", "pads"):
        if key not in data:
            raise PlateError(f"{path}: missing required key '{key}'")
    pads = data["pads"]
    if not isinstance(pads, dict):
        raise PlateError(f"{path}: 'pads' must be an object with keys \"1\"..\"9\"")
    labels = {}
    for pad in PAD_IDS:
        if str(pad) not in pads:
            raise PlateError(f"{path}: pads is missing \"{pad}\"")
        labels[pad] = _text(pads[str(pad)], _LABEL_KEYS, f"pad {pad}")
    extra = sorted(set(pads) - {str(p) for p in PAD_IDS})
    if extra:
        raise PlateError(f"{path}: unexpected pad keys {extra} (only \"1\"..\"9\" exist)")
    title = data.get("title") or data.get("name") or path.stem
    return Plate(
        path=str(path),
        sha256=hashlib.sha256(raw).hexdigest(),
        title=str(title),
        question=_text(data["question"], _QUESTION_KEYS, "question"),
        answer_key=data["answer_key"],
        labels=labels,
    )
