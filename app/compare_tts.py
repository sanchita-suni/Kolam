"""Quick comparison of offline English voices on this machine.

Times each voice on the same two texts (a pad label and a long question)
and writes one WAV per voice into ./samples so they can be compared by ear.

    python app/compare_tts.py
"""
from __future__ import annotations

import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kolam import config  # noqa: E402

LABEL = "Junction A, where the wire splits into two branches."
LONG = ("This is a circuit with a battery, a switch and two lamps. Are the two lamps connected in series "
        "or in parallel, and what happens to lamp two if lamp one is removed?")
OUT = config.ROOT / "samples"


def save(path: Path, audio: np.ndarray, rate: int) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


def piper_rows():
    from kolam.tts import PiperSynth
    rows = []
    for onnx in sorted((config.MODELS_DIR / "piper").glob("*.onnx")):
        synth = PiperSynth(onnx.stem)
        synth("Warm up.")
        timings = []
        for text in (LABEL, LONG):
            start = time.perf_counter()
            audio = synth(text)
            timings.append((time.perf_counter() - start, len(audio) / synth.rate))
        save(OUT / f"piper_{onnx.stem}.wav", np.concatenate([synth(LABEL), np.zeros(synth.rate // 2, np.float32), synth(LONG)]), synth.rate)
        rows.append((f"Piper {onnx.stem}", f"{synth.rate} Hz", timings))
    return rows


def windows_rows():
    """Windows SAPI voices through PowerShell (System.Speech), no extra package."""
    script = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
foreach ($v in $s.GetInstalledVoices()) {
  $name = $v.VoiceInfo.Name
  if ($v.VoiceInfo.Culture.Name -notlike 'en-*') { continue }
  $s.SelectVoice($name)
  $s.SetOutputToNull(); $s.Speak('Warm up.')
  $times = @()
  foreach ($t in @($args[1], $args[2])) {
    $s.SetOutputToNull()
    $sw = [Diagnostics.Stopwatch]::StartNew(); $s.Speak($t); $sw.Stop()
    $times += $sw.Elapsed.TotalSeconds
  }
  $file = Join-Path $args[0] ('windows_' + ($name -replace ' ', '_') + '.wav')
  $s.SetOutputToWaveFile($file); $s.Speak($args[1]); $s.Speak($args[2]); $s.SetOutputToNull()
  Write-Output ("{0}|{1}|{2}|{3}" -f $name, $times[0], $times[1], $file)
}
"""
    ps1 = OUT / "_voices.ps1"
    ps1.write_text(script, encoding="utf-8")
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), str(OUT), LABEL, LONG],
            capture_output=True, text=True, timeout=180,
        )
    finally:
        ps1.unlink(missing_ok=True)
    rows = []
    for line in done.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) != 4:
            continue
        name, t_label, t_long, wav = parts
        rows.append((f"Windows {name}", "SAPI 5", [(float(t_label), None), (float(t_long), None)]))
    if done.returncode != 0 and not rows:
        print("Windows voices could not be measured:", done.stderr.strip()[:300])
    return rows


def main() -> None:
    OUT.mkdir(exist_ok=True)
    rows = piper_rows() + windows_rows()
    print(f"\n{'voice':<42}{'format':<12}{'label: time to audio':>22}{'question: time to audio':>26}")
    for name, fmt, timings in rows:
        cells = []
        for seconds, audio_s in timings:
            cells.append(f"{seconds:.2f} s" + (f" for {audio_s:.1f} s" if audio_s else ""))
        print(f"{name:<42}{fmt:<12}{cells[0]:>22}{cells[1]:>26}")
    print(f"\nListen to the samples in {OUT}")


if __name__ == "__main__":
    main()
