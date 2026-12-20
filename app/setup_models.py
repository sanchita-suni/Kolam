"""Download the speech models once. After this the station runs fully offline.

    python app/setup_models.py            models the app needs
    python app/setup_models.py --bench    also the extra candidates used by bench_stt.py / compare_tts.py

Uses only the standard library. Interrupted downloads resume.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kolam import config  # noqa: E402

HF = "https://huggingface.co"
WHISPER_REPOS = {
    "small.en": "Systran/faster-whisper-small.en",
    "medium.en": "Systran/faster-whisper-medium.en",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "distil-large-v3": "Systran/faster-distil-whisper-large-v3",
}
WHISPER_SKIP = (".md", ".gitattributes", ".msgpack", ".h5", ".ot", ".safetensors")
PIPER_REPO = "rhasspy/piper-voices"
BENCH_WHISPER = ("small.en", "medium.en", "large-v3-turbo", "distil-large-v3")
BENCH_VOICES = ("en_US-lessac-medium", "en_US-lessac-high", "en_GB-cori-high")


def _request(url: str, start: int = 0):
    headers = {"User-Agent": "kolam-setup"}
    if start:
        headers["Range"] = f"bytes={start}-"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)


def download(url: str, dest: Path, expected_size: int | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (expected_size is None or dest.stat().st_size == expected_size):
        print(f"  have   {dest.name}")
        return
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, 9):
        start = part.stat().st_size if part.exists() else 0
        try:
            with _request(url, start) as resp:
                if start and resp.status != 206:
                    start = 0
                total = start + int(resp.headers.get("Content-Length") or 0)
                with open(part, "ab" if start else "wb") as out:
                    done, shown = start, -1
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        pct = int(done * 100 / total) if total else 0
                        if pct // 10 != shown:
                            shown = pct // 10
                            print(f"  get    {dest.name}  {done >> 20} / {total >> 20} MB", flush=True)
            if expected_size is not None and part.stat().st_size != expected_size:
                raise IOError(f"size {part.stat().st_size}, expected {expected_size}")
            part.replace(dest)
            return
        except urllib.error.HTTPError as exc:
            if exc.code == 416:                 # already complete
                part.replace(dest)
                return
            print(f"  retry {attempt}: {exc}")
        except Exception as exc:                # noqa: BLE001 - network errors of any kind: retry
            print(f"  retry {attempt}: {exc}")
    raise SystemExit(f"could not download {url}")


def get_whisper(name: str) -> None:
    repo = WHISPER_REPOS[name]
    dest = config.MODELS_DIR / "whisper" / name
    print(f"Whisper model {name}  ->  {dest}")
    with _request(f"{HF}/api/models/{repo}?blobs=true") as resp:
        info = json.load(resp)
    for item in info["siblings"]:
        fname = item["rfilename"]
        if fname.endswith(WHISPER_SKIP) or "/" in fname:
            continue
        download(f"{HF}/{repo}/resolve/main/{fname}", dest / fname, item.get("size"))


def get_voice(name: str) -> None:
    lang, speaker, quality = name.split("-")
    base = f"{HF}/{PIPER_REPO}/resolve/main/{lang[:2]}/{lang}/{speaker}/{quality}/{name}.onnx"
    dest = config.MODELS_DIR / "piper"
    print(f"Piper voice {name}  ->  {dest}")
    download(base + ".json", dest / f"{name}.onnx.json")
    download(base, dest / f"{name}.onnx")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bench", action="store_true", help="also download the benchmark candidates")
    parser.add_argument("--whisper", nargs="*", help="only these Whisper models")
    parser.add_argument("--voice", nargs="*", help="only these Piper voices")
    args = parser.parse_args()
    whisper = [config.STT_FALLBACK_CPU_MODEL, config.STT_MODEL]
    voices = [config.TTS_VOICE]
    if args.bench:
        whisper += [m for m in BENCH_WHISPER if m not in whisper]
        voices += [v for v in BENCH_VOICES if v not in voices]
    if args.whisper is not None or args.voice is not None:
        whisper, voices = args.whisper or [], args.voice or []
    for voice in voices:
        get_voice(voice)
    for model in dict.fromkeys(whisper):
        get_whisper(model)
    print("Done. Models are in", config.MODELS_DIR)


if __name__ == "__main__":
    main()
