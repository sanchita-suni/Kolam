"""Exam-format answer lines: notation and layout only.

The rule this module lives by, the same rule a human scribe follows: it may
change how something is WRITTEN (digits, subscripts, operator signs, unit
symbols, brackets, a capital letter, a full stop). It may never add, remove,
correct, complete, compute, reorder or hint. No language model; plain rules,
the same output every time.

The only words it removes are the fillers um / uh / er and an immediately
repeated word ("the the").

safe_format() is the only entry point the app uses. After formatting it runs
check_no_additions(): both the transcript and the formatted line are reduced
to a plain sequence of content tokens (see canon()), and the two sequences
must be identical. If they are not, or the formatter raises, the transcript
itself is used for that line and the fallback is reported.

Bump FORMATTER_VERSION whenever a rule changes: it is written to the audit
log with every line.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

FORMATTER_VERSION = "1.0.0"

FILLERS = {"um", "uh", "er"}
SUBSCRIPT = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
UNSUBSCRIPT = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")

UNITS = {
    "ohm": "Ω", "ohms": "Ω", "volt": "V", "volts": "V", "amp": "A", "amps": "A",
    "ampere": "A", "amperes": "A", "watt": "W", "watts": "W",
}
UNIT_SPEECH = {"Ω": ("ohm", "ohms"), "V": ("volt", "volts"), "A": ("amp", "amps"), "W": ("watt", "watts")}

SMALL = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALES = {"thousand": 1000, "million": 1000000}
DIGIT_WORDS = {w: str(v) for w, v in SMALL.items() if v < 10}
NUMBER_WORDS = set(SMALL) | set(TENS) | set(SCALES) | {"hundred"}


# ------------------------------------------------------------------ numbers
def parse_number(words: list[str], i: int):
    """Read a spoken number starting at words[i] (lower case).
    Returns (digits as text, index after it), or None.
    "twelve" -> 12, "twenty five" -> 25, "one hundred and twenty" -> 120,
    "two point five" -> 2.5, "point five" -> 0.5. "two five" is two numbers."""
    j, total, current, last, seen = i, 0, 0, None, False
    while j < len(words):
        w = words[j]
        if w in SMALL:
            value = SMALL[w]
            if last in ("small", "teen"):
                break
            if last == "tens" and not 1 <= value <= 9:
                break
            current += value
            last = "teen" if value >= 10 else "small"
        elif w in TENS:
            if last in ("small", "teen", "tens"):
                break
            current += TENS[w]
            last = "tens"
        elif w == "hundred" and seen and last in ("small", "teen", "tens") and 0 < current < 100:
            current *= 100
            last = "hundred"
        elif w in SCALES and seen and current > 0 and last != "scale":
            total += current * SCALES[w]
            current = 0
            last = "scale"
        elif (w == "and" and last in ("hundred", "scale") and j + 1 < len(words)
              and (words[j + 1] in SMALL or words[j + 1] in TENS)):
            j += 1
            continue
        else:
            break
        seen = True
        j += 1
    text = str(total + current) if seen else None
    if j + 1 < len(words) and words[j] == "point" and words[j + 1] in DIGIT_WORDS:
        k, frac = j + 1, ""
        while k < len(words) and words[k] in DIGIT_WORDS:
            frac += DIGIT_WORDS[words[k]]
            k += 1
        return (text or "0") + "." + frac, k
    if not seen:
        return None
    return text, j


def _canon_number(text: str) -> str:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return text
    return format(value.normalize(), "f")


# ------------------------------------------------------------------- tokens
@dataclass
class Tok:
    kind: str                   # word num sym op unit lpar rpar pow sqrt punct there4 group
    text: str                   # what is written
    speech: str = ""            # what is said in read-back
    src: list = field(default_factory=list)     # the original word tokens, to undo a tentative rule
    tight: bool = False         # written without spaces around it (the / of 1/R)
    implicit: bool = False      # a bracket added for grouping, not one the student said
    maybe: str = ""             # tentative: "one" (lone number one), "letter" (lone A or I), "ctx" (needs operands)
    need: str = ""              # for maybe == "ctx": "both", "right" or "left"


@dataclass(frozen=True)
class Formatted:
    text: str                   # the line as written
    speech: str                 # the line as read back (maths speech, no raw symbols)
    ambiguous: bool = False     # grouping was a guess; ask the student
    fallback: bool = False      # the safety check failed; text is the transcript itself
    reason: str = ""


_LEX = re.compile(r"[A-Za-z]\d{1,2}(?![\dA-Za-z])|[A-Za-z]+(?:['’\-][A-Za-z]+)*|\d+(?:\.\d+)?|[^\sA-Za-z\d]")

# (words) -> (kind, text, speech, need)   need "" = always applies
PHRASES = [
    (("square", "root", "of"), ("sqrt", "√", "square root of", "right")),
    (("is", "equal", "to"), ("op", "=", "equals", "")),
    (("multiplied", "by"), ("op", "×", "times", "")),
    (("divided", "by"), ("op", "/", "over", "")),
    (("open", "bracket"), ("lpar", "(", "open bracket", "")),
    (("close", "bracket"), ("rpar", ")", "close bracket", "")),
    (("all", "over"), ("group", "allover", "", "both")),
    (("the", "whole"), ("group", "whole", "", "whole")),
    (("equals",), ("op", "=", "equals", "")),
    (("times",), ("op", "×", "times", "both")),
    (("into",), ("op", "×", "times", "both")),
    (("over",), ("op", "/", "over", "both")),
    (("by",), ("op", "/", "over", "by")),
    (("plus",), ("op", "+", "plus", "both")),
    (("minus",), ("op", "−", "minus", "right")),
    (("squared",), ("pow", "²", "squared", "left")),
    (("cubed",), ("pow", "³", "cubed", "left")),
]
OPERATOR_FOLLOWERS = {"squared", "cubed", "divided", "over", "into", "times", "plus", "minus", "multiplied", "all"}
MATH_KINDS = {"num", "sym", "op", "unit", "lpar", "rpar", "pow", "sqrt", "group"}
SENTENCE_END = {".", "?", "!"}


_LETTER_HYPHEN = re.compile(r"\b([A-Za-z])-(?=(?:\d{1,2}|" + "|".join(sorted(NUMBER_WORDS)) + r")\b)", re.IGNORECASE)


def _lex(text: str) -> list[Tok]:
    toks = []
    for piece in _LEX.findall(text):
        if piece[0].isdigit():
            toks.append(Tok("num", piece, piece))
        elif piece[0].isalpha():
            parts = re.split(r"-", piece)
            if len(parts) > 1 and all(p.lower() in NUMBER_WORDS for p in parts):
                toks.extend(Tok("word", p, p) for p in parts)       # "twenty-five"
            else:
                toks.append(Tok("word", piece, piece))
        else:
            toks.append(Tok("punct", piece, piece))
    return toks


def _is_word(tok: Tok, *lowered: str) -> bool:
    return tok.kind == "word" and tok.text.lower() in lowered


def _drop_fillers_and_repeats(toks: list[Tok]) -> list[Tok]:
    out: list[Tok] = []
    skip_comma = False
    for tok in toks:
        if tok.kind == "word" and tok.text.lower() in FILLERS:
            skip_comma = True
            continue
        if skip_comma and tok.kind == "punct" and tok.text == ",":
            skip_comma = False
            continue
        skip_comma = False
        if (tok.kind == "word" and out and out[-1].kind == "word" and len(tok.text) > 1
                and tok.text.lower() == out[-1].text.lower() and tok.text.lower() not in NUMBER_WORDS):
            continue                                                # "the the"
        out.append(tok)
    return out


def _numbers(toks: list[Tok]) -> list[Tok]:
    out, i = [], 0
    while i < len(toks):
        if toks[i].kind == "word":
            j = i
            while j < len(toks) and toks[j].kind == "word":
                j += 1
            words = [t.text.lower() for t in toks[i:j]]
            parsed = parse_number(words, 0)
            if parsed:
                text, used = parsed
                tok = Tok("num", text, text, src=toks[i:i + used])
                if used == 1 and words[0] == "one":
                    tok.maybe = "one"           # "one" is often not a number: "the first one"
                out.append(tok)
                i += used
                continue
        out.append(toks[i])
        i += 1
    return out


def _sentence_start(out: list[Tok]) -> bool:
    return not out or (out[-1].kind == "punct" and out[-1].text in SENTENCE_END)


def _symbols(toks: list[Tok]) -> list[Tok]:
    out, i = [], 0
    while i < len(toks):
        tok = toks[i]
        if tok.kind == "word" and re.fullmatch(r"[A-Za-z]\d{1,2}", tok.text):          # "R1"
            letter, digits = tok.text[0].upper(), tok.text[1:]
            out.append(Tok("sym", letter + digits.translate(SUBSCRIPT), f"{letter} {digits}", src=[tok]))
        elif tok.kind == "word" and len(tok.text) == 1 and tok.text.isalpha():
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            article = tok.text == "a" or tok.text == "i" or (tok.text == "A" and _sentence_start(out))
            if (nxt is not None and nxt.kind == "num" and nxt.text.isdigit() and int(nxt.text) < 100
                    and not article):
                letter = tok.text.upper()                                               # "R one", "r 1"
                out.append(Tok("sym", letter + nxt.text.translate(SUBSCRIPT), f"{letter} {nxt.text}",
                               src=[tok] + (nxt.src or [nxt])))
                i += 2
                continue
            if tok.text.isupper() and tok.text not in ("A", "I"):
                out.append(Tok("sym", tok.text, tok.text, src=[tok]))
            elif tok.text.isupper():
                out.append(Tok("sym", tok.text, tok.text, src=[tok], maybe="letter"))
            else:
                out.append(tok)
        else:
            out.append(tok)
        i += 1
    return out


def _phrases(toks: list[Tok]) -> list[Tok]:
    out, i = [], 0
    while i < len(toks):
        matched = False
        if toks[i].kind == "word":
            for words, (kind, text, speech, need) in PHRASES:
                n = len(words)
                if i + n <= len(toks) and all(_is_word(toks[i + k], words[k]) for k in range(n)):
                    tok = Tok(kind, text, speech, src=toks[i:i + n])
                    if need:
                        tok.maybe, tok.need = "ctx", need
                    out.append(tok)
                    i += n
                    matched = True
                    break
        if not matched:
            out.append(toks[i])
            i += 1
    return out


def _operand_left(tok: Tok | None) -> bool:
    """Can this token end an operand (stand to the left of an operator)?"""
    if tok is None or tok.maybe == "ctx":
        return False
    return tok.kind in ("num", "sym", "unit", "rpar", "pow") or (tok.kind == "group" and tok.text == "whole")


def _operand_right(tok: Tok | None) -> bool:
    """Can this token start an operand (stand to the right of an operator)?"""
    if tok is None:
        return False
    if tok.kind in ("num", "sym", "lpar"):
        return True
    return tok.kind == "sqrt" or (tok.kind == "op" and tok.text == "−")


def _resolve(toks: list[Tok]) -> list[Tok]:
    # units: only straight after a number or a symbol
    for i, tok in enumerate(toks):
        if tok.kind == "word" and tok.text.lower() in UNITS and i > 0 and toks[i - 1].kind in ("num", "sym"):
            symbol = UNITS[tok.text.lower()]
            toks[i] = Tok("unit", symbol, "", src=[tok])
    # rules that need maths on one or both sides; otherwise the words stay words
    out: list[Tok] = []
    for i, tok in enumerate(toks):
        if tok.maybe != "ctx":
            out.append(tok)
            continue
        prev = out[-1] if out else None
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        left, right = _operand_left(prev), _operand_right(nxt)
        if tok.need == "both":
            ok = left and right
        elif tok.need == "right":
            ok = right
        elif tok.need == "left":
            ok = left
        elif tok.need == "by":                  # "one by R": a number, then by, then a number or symbol
            ok = prev is not None and prev.kind == "num" and nxt is not None and nxt.kind in ("num", "sym")
            tok.tight = ok
        else:                                   # "the whole": after an operand, before an operator word
            ok = left and nxt is not None and (
                nxt.kind in ("op", "pow", "group") or _is_word(nxt, *OPERATOR_FOLLOWERS))
        if ok:
            tok.maybe = ""
            out.append(tok)
        else:
            out.extend(tok.src)
    # a lone "one", and a lone capital A or I, count as maths only next to maths
    mathy = ("op", "unit", "pow", "lpar", "rpar", "sqrt", "group")
    final: list[Tok] = []
    for i, tok in enumerate(out):
        if tok.maybe in ("one", "letter"):
            prev = out[i - 1] if i > 0 else None
            nxt = out[i + 1] if i + 1 < len(out) else None
            if any(n is not None and n.kind in mathy for n in (prev, nxt)):
                tok.maybe = ""
                final.append(tok)
            else:
                final.extend(tok.src)
        else:
            final.append(tok)
    return final


def _has_binary(seg: list[Tok]) -> bool:
    return any(t.kind == "op" and not t.tight for t in seg)


def _wrap(seg: list[Tok], close_speech: str = "") -> list[Tok]:
    """Put a grouping bracket round a segment that holds more than one operand."""
    if not _has_binary(seg):
        return seg
    if seg[0].kind == "lpar" and seg[-1].kind == "rpar":
        return seg
    return [Tok("lpar", "(", "", implicit=True)] + seg + [Tok("rpar", ")", close_speech, implicit=True)]


def _segment_bounds(run: list[Tok], at: int) -> tuple[int, int]:
    """The stretch of a maths run around position `at`, limited by = signs."""
    start = at
    while start > 0 and not (run[start - 1].kind == "op" and run[start - 1].text == "="):
        start -= 1
    end = at + 1
    while end < len(run) and not (run[end].kind == "op" and run[end].text == "="):
        end += 1
    return start, end


def _group_run(run: list[Tok]) -> tuple[list[Tok], bool]:
    ambiguous = False
    explicit = any(t.kind in ("lpar", "rpar", "group") for t in run)
    # square root: bracket its operand
    i = 0
    while i < len(run):
        if run[i].kind == "sqrt" and i + 1 < len(run) and run[i + 1].kind in ("num", "sym"):
            run[i + 1:i + 2] = [Tok("lpar", "(", "", implicit=True), run[i + 1], Tok("rpar", ")", "", implicit=True)]
            i += 3
        i += 1
    # "the whole": bracket what came before it
    while True:
        at = next((k for k, t in enumerate(run) if t.kind == "group" and t.text == "whole"), None)
        if at is None:
            break
        start, _ = _segment_bounds(run, at)
        run[start:at + 1] = _wrap(run[start:at], close_speech=", the whole,")
    # "all over": everything before it over everything after it
    while True:
        at = next((k for k, t in enumerate(run) if t.kind == "group" and t.text == "allover"), None)
        if at is None:
            break
        start, end = _segment_bounds(run, at)
        slash = Tok("op", "/", ", all over,", src=run[at].src)
        run[start:end] = _wrap(run[start:at]) + [slash] + _wrap(run[at + 1:end])
    # a bare "divided by" next to a plus or minus: which part is divided?
    if not explicit:
        slashes = [k for k, t in enumerate(run) if t.kind == "op" and t.text == "/" and not t.tight]
        for at in slashes[:1]:
            start, end = _segment_bounds(run, at)
            left, right = run[start:at], run[at + 1:end]
            sums = [t for t in left + right if t.kind == "op" and t.text in ("+", "−")]
            if sums:
                ambiguous = True
                if len(slashes) == 1:           # the common reading: (everything before) / (everything after)
                    run[at].speech = ", all over,"
                    run[start:end] = _wrap(left) + [run[at]] + _wrap(right)
    return run, ambiguous


def _group(toks: list[Tok]) -> tuple[list[Tok], bool]:
    out, ambiguous, i = [], False, 0
    while i < len(toks):
        if toks[i].kind in MATH_KINDS:
            j = i
            while j < len(toks) and toks[j].kind in MATH_KINDS:
                j += 1
            run, flag = _group_run(toks[i:j])
            out.extend(run)
            ambiguous = ambiguous or flag
            i = j
        else:
            out.append(toks[i])
            i += 1
    return out, ambiguous


def _emit(toks: list[Tok]) -> tuple[str, str]:
    text_parts: list[str] = []
    speech_parts: list[str] = []
    prev: Tok | None = None
    for i, tok in enumerate(toks):
        unary = tok.kind == "op" and tok.text == "−" and not _operand_left(prev)
        space = prev is not None
        if prev is not None:
            if tok.kind in ("rpar", "pow") or (tok.kind == "punct" and tok.text in ",.;:?!"):
                space = False
            elif prev.kind in ("lpar", "sqrt") or tok.tight or prev.tight:
                space = False
            elif prev.kind == "op" and prev.text == "−" and getattr(prev, "_unary", False):
                space = False
        tok._unary = unary                      # type: ignore[attr-defined]
        text_parts.append((" " if space else "") + tok.text)
        # ---- speech
        if tok.kind == "unit":
            singular, plural = UNIT_SPEECH[tok.text]
            said = singular if prev is not None and prev.kind == "num" and prev.text == "1" else plural
        elif tok.kind == "punct":
            said = tok.text if tok.text in ",.;:?!" else ""
        else:
            said = tok.speech
        if said:
            speech_parts.append(said)
        prev = tok
    text = "".join(text_parts).strip()
    speech = " ".join(speech_parts)
    speech = re.sub(r"\s+([,.;:?!])", r"\1", speech)
    speech = re.sub(r",\s*,", ",", speech)
    speech = re.sub(r"\s{2,}", " ", speech).strip(" ,")
    return text, speech


def format_line(transcript: str) -> Formatted:
    """Apply the notation rules. Use safe_format() in the app: it adds the check."""
    # The recogniser sometimes writes "R-two" or "R-2": the hyphen is spelling, not a minus.
    text = _LETTER_HYPHEN.sub(r"\1 ", " ".join(transcript.split()))
    toks = _lex(text)
    toks = _drop_fillers_and_repeats(toks)
    toks = _numbers(toks)
    toks = _symbols(toks)
    toks = _phrases(toks)
    toks = _resolve(toks)
    if toks and _is_word(toks[0], "therefore"):
        toks[0] = Tok("there4", "∴", "therefore", src=[toks[0]])
        if len(toks) > 1 and toks[1].kind == "punct" and toks[1].text == ",":
            del toks[1]
    toks, ambiguous = _group(toks)
    text, speech = _emit(toks)
    if not text:
        return Formatted("", "")
    first = next((k for k, ch in enumerate(text) if ch.isalpha()), None)
    if toks[0].kind == "word" and first is not None:
        text = text[:first] + text[first].upper() + text[first + 1:]
    if text[-1] not in ".?!":
        text += "."
    return Formatted(text, speech.rstrip("."), ambiguous)


# -------------------------------------------------------------- safety net
_CANON_SYMBOLS = {
    "×": " times ", "/": " over ", "=": " equals ", "+": " plus ", "−": " minus ", "²": " squared ",
    "³": " cubed ", "√": " sqrt ", "Ω": " ohm ", "∴": " therefore ", "(": " ", ")": " ", "-": " ", "’": "'",
}
_CANON_PHRASES = [
    (("is", "equal", "to"), ["equals"]), (("square", "root", "of"), ["sqrt"]), (("multiplied", "by"), ["times"]),
    (("divided", "by"), ["over"]), (("all", "over"), ["over"]), (("open", "bracket"), []),
    (("close", "bracket"), []), (("the", "whole"), []), (("into",), ["times"]), (("by",), ["over"]),
    (("ohms",), ["ohm"]), (("volt",), ["v"]), (("volts",), ["v"]), (("amp",), ["a"]), (("amps",), ["a"]),
    (("ampere",), ["a"]), (("amperes",), ["a"]), (("watt",), ["w"]), (("watts",), ["w"]),
]


def canon(text: str) -> list[str]:
    """Reduce a line, spoken or formatted, to its content tokens in order.
    Notation differences disappear ("R two" and "R₂", "into" and "×",
    "six ohms" and "6 Ω"); everything else stays. Punctuation, brackets,
    capitals, the fillers and doubled words do not count as content."""
    text = re.sub(r"([₀-₉]+)", lambda m: " " + m.group(1).translate(UNSUBSCRIPT) + " ", text)
    for symbol, word in _CANON_SYMBOLS.items():
        text = text.replace(symbol, word)
    words = re.findall(r"[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)?", text.lower())
    words = [w for w in words if w not in FILLERS]
    out: list[str] = []
    i = 0
    while i < len(words):
        if words[i][0].isdigit():
            out.append(_canon_number(words[i]))
            i += 1
            continue
        parsed = parse_number(words, i)
        if parsed:
            out.append(_canon_number(parsed[0]))
            i = parsed[1]
            continue
        for phrase, replacement in _CANON_PHRASES:
            if tuple(words[i:i + len(phrase)]) == phrase:
                out.extend(replacement)
                i += len(phrase)
                break
        else:
            out.append(words[i])
            i += 1
    deduped: list[str] = []
    for w in out:
        if deduped and deduped[-1] == w and len(w) > 1 and w[0].isalpha():
            continue
        deduped.append(w)
    return deduped


def check_no_additions(transcript: str, formatted: str) -> bool:
    """True if the formatted line holds exactly the transcript's content
    tokens, in the same order, and nothing else."""
    return canon(transcript) == canon(formatted)


def safe_format(transcript: str, formatter=format_line) -> Formatted:
    """Format a line; if the result fails the check, keep the transcript."""
    transcript = " ".join(transcript.split())
    try:
        result = formatter(transcript)
    except Exception as exc:    # noqa: BLE001 - any formatter bug must fall back, never lose the answer
        return Formatted(transcript, transcript, fallback=True, reason=f"formatter error: {exc!r}")
    if not check_no_additions(transcript, result.text):
        return Formatted(transcript, transcript, fallback=True, reason="no-additions check failed")
    return result
