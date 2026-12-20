# Kolam

An exam station for reading a tactile circuit diagram by touch and answering by voice.

A student who cannot see the page puts their hands on a 3D-printed plate. Nine capacitive pads sit under the plate in a 3x3 grid. A deliberate gesture on a part of the diagram speaks its name. When ready, the student says "answer", speaks, hears the transcript read back word for word, and submits by voice. Everything is logged.

Author: Sanchita Sunil

## Status: what has and has not been tested

Read this before relying on anything.

| Part | Status |
|---|---|
| Gesture detector, state machine, command matching, plate loading, audit log | Unit tested, 115 tests pass |
| Whole exam flow with the simulator | Scripted dry run passes (output below), real speech models, no human |
| Camera window | Run through a whole session with simulated key presses. Layout seen in screenshots for the Question and Exploring screens only; screenshots of the later screens came out black after the final font change, so their layout was not looked at |
| Microphone and speaker | Opened on this laptop; `check_audio.py` spoke through the default output and recorded 4 s from the default microphone without errors. Nobody was speaking, so nothing was transcribed. Nobody listened to confirm the sound was audible |
| Speech to text | Measured on the GPU with synthetic speech. **Not tested with a human voice** |
| Firmware | Compiles for Uno + MPR121, ESP32 + MPR121 and ESP32 touch pins. Its logic passes 33 checks on a PC against a simulated MPR121. **Never run on a real board** |
| Serial path in the app | Tested against a fake board over a local socket (events, CAL, unplug, reconnect). **Never run against real hardware** |
| Thresholds through 3 mm PLA | **Starting guesses.** They must be tuned on the real plate (see Tuning) |
| `app/tune.py` | Parsing and threshold suggestion unit tested. **Never run against a board** |
| The real plate file | `plates/kolam_plate1_circuit.json` **was not in the folder** when this was built. Everything was run with `tests/fixtures/sample_plate.json`, which is a made-up stand-in |

## Setup (once)

Windows, Python 3.11, an NVIDIA GPU with a current driver. No separate CUDA install is needed.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app\setup_models.py
```

The last command downloads the speech models into `models\` (about 2.2 GB). After that the station needs no network at all: models are loaded from that folder only, and no cloud service is used anywhere.

Put the plate file at `plates\kolam_plate1_circuit.json`. Format:

```json
{
  "question": "...",
  "answer_key": "...",
  "pads": { "1": "spoken label for pad 1", "2": "...", "9": "..." }
}
```

Pad 1 is bottom-left, numbering goes row by row, pad 9 is top-right. A pad entry may also be an object with a `"label"` field. The app refuses to start, with a message saying what is wrong, if a pad is missing or empty. The answer key is loaded but never shown or spoken; this MVP does not grade.

## Run

```
run.bat                              keyboard simulator
run.bat --source serial              pads from the board, port found automatically
run.bat --source serial --port COM5
run.bat --plate tests\fixtures\sample_plate.json     try it before the real plate file exists
```

Other options: `--fullscreen`, `--mic N`, `--speaker N`, `--list-devices`.

Before filming, run the sound check. It speaks one sentence, listens for four seconds and prints what it heard:

```
.venv\Scripts\python app\check_audio.py
```

### How a session goes

1. **Question.** The station reads the question, then a one-sentence reminder of the gestures.
2. **Exploring.** A label is spoken only on a deliberate gesture:
   - **double tap** a pad, or
   - **hold** one pad for 0.7 s while no other pad changes.

   A pad held longer than 3 s is treated as a resting hand and ignored. Fingers that land together (within 0.3 s) are a hand arriving, not a gesture. A hand held still on other pads does not block a gesture; a pad that changes during a hold restarts its 0.7 s. A new gesture cuts off whatever is being spoken.
3. **Answering.** Say **"answer"** (or press Space). After the beep, speak. The recording ends after 3 s of silence, or when Space is pressed.
4. **Review.** The transcript is read back. Then say one of:
   - **"submit"**
   - **"start again"** (discard and record a new answer)
   - **"change the last sentence"** (record a replacement for the last sentence only)
   - **"repeat the question"**

   Labels can still be heard during review.
5. **Submitted.** The answer, its SHA-256 and the timings are written.

### Keys

| Key | Does |
|---|---|
| 1 to 9 | Pads, simulator only. Hold the key to hold the pad. The number pad has the same layout as the plate |
| Space | Start answering; finish the recording |
| S, A, C, Q | Submit, start again, change the last sentence, repeat the question (stand-ins for the voice commands) |
| F2 | New session |
| F5 | Recalibrate the board (serial only; hands off the plate) |
| F11, Esc | Full screen, quit |

### The window

For the camera: the five states with the current one lit (red while recording), the 3x3 grid, the transcript in large text, and a footer with the timer, labels heard and edits.

- blue pad: being touched
- grey pad: resting hand
- yellow pad: its label is being spoken (the label text is shown under the grid)

The transcript updates live while the student speaks (a preview about every 2.5 s). The final text comes from one pass over the whole recording when it ends.

## What gets written

**`sessions\<session id>\audit.jsonl`**: one JSON object per line, appended and flushed to disk as it happens, never rewritten. Each line has a sequence number, a UTC timestamp and seconds since session start. Events:

| Event | Meaning |
|---|---|
| `session_start` | Plate file and its SHA-256, question, labels, gesture settings, speech models |
| `touch`, `release` | Every pad change |
| `gesture`, `gesture_ignored` | Double tap or hold detected; ignored when gestures do not apply (while recording, after submit) |
| `speak`, `speech_end` | Everything the station said (labels carry the pad number), and whether it finished or was interrupted |
| `utterance`, `command`, `key` | Everything heard outside a recording, the command it matched, key presses |
| `recording_started`, `recording_ended`, `recording_transcribed` | Each recording: why it ended, length, text, speech-to-text latency, WAV file name |
| `transcript_version` | Each version of the answer, why it was made, and the sentence replaced if any |
| `final_answer` | Final text, its SHA-256, time, labels heard, edits |
| `state`, `source_status`, `error`, `session_end` | State changes, board connection, problems |

The recordings themselves are saved next to the log as `recording_NN.wav`.

To check a hash by hand (PowerShell):

```
$t = (Get-Content sessions\<id>\audit.jsonl | ConvertFrom-Json | ? event -eq final_answer).text
[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($t))).Replace('-','').ToLower()
```

**`results.csv`**: one row per submitted session: `session_id, submitted_at_utc, plate, time_to_submit_s, labels_heard, edits, answer_sha256`. Time runs from the moment the question starts to the moment of submit. Edits counts "start again" and "change the last sentence".

## Hardware

One printed plate, 180 x 130 mm, on a base with nine pads:

```
  7  8  9      top of the plate
  4  5  6
  1  2  3      bottom (student's side)
```

The firmware is one sketch, `firmware\kolam_pads\kolam_pads.ino`, with no library to install. Choose the build with one line at the top:

```cpp
#define SENSOR SENSOR_MPR121         // MPR121 on an ESP32, or on an Arduino
#define SENSOR SENSOR_ESP32_TOUCH    // the ESP32's own touch pins
```

The board was not specified when this was written, so all three options are supported and none has been run on hardware.

### Wiring A: MPR121 breakout

| MPR121 pin | ESP32 dev board | Arduino Uno / Nano |
|---|---|---|
| VIN / 3.3V | 3V3 | 3.3V |
| GND | GND | GND |
| SDA | GPIO 21 | A4 |
| SCL | GPIO 22 | A5 |
| ADDR | not connected (address 0x5A) | not connected |
| IRQ | not connected | not connected |

| Pad | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| MPR121 electrode | ELE0 | ELE1 | ELE2 | ELE3 | ELE4 | ELE5 | ELE6 | ELE7 | ELE8 |

The MPR121 chip is a 3.3 V part. Power it from 3.3 V. On a 5 V Arduino, only use a breakout that says its I2C pins are 5 V safe (the Adafruit one is); with a bare 3.3 V-only board, add a level shifter. If the pads are wired in another order, change `PAD_TO_ELECTRODE` at the top of the sketch.

### Wiring B: ESP32 touch pins (original ESP32 dev board)

| Pad | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| GPIO | 4 | 15 | 13 | 12 | 14 | 27 | 33 | 32 | 2 |

GPIO 2 drives the on-board LED on many dev boards, which makes that pad less sensitive. GPIO 12 and 15 are boot-strap pins: a bare pad on them is fine, but do not add pull-up resistors. Change `PAD_TO_GPIO` if you wire it differently.

### Flashing

Open the sketch in the Arduino IDE, pick the board and port, upload. Serial is 115200 baud. Keep hands off the plate while it boots: it measures the untouched baseline then.

### Serial protocol

| Line | Direction | Meaning |
|---|---|---|
| `T,<pad>` | board to PC | pad touched (1 to 9) |
| `R,<pad>` | board to PC | pad released |
| `V,<9 raw>,<9 delta>` | board to PC | RAW mode only, 20 lines a second |
| `# ...` | board to PC | information; the app ignores it |
| `CAL` | PC to board | release everything, measure a fresh baseline |
| `RAW` / `RUN` | PC to board | start / stop streaming raw values |

## Tuning thresholds through the plate

Every threshold is a constant at the top of the sketch. The defaults are guesses; 3 mm of PLA makes the signal small, so expect to change them.

1. Flash the board, mount the plate, close the Arduino serial monitor.
2. Run `.venv\Scripts\python app\tune.py` (add `--port COM5` if it cannot find the board).
3. Hands off for 5 seconds while it measures noise.
4. Press each pad firmly through the plate, one at a time, a few times. Watch the `delta` column: it should rise clearly above the `noise` column on the pad you press, and stay near zero on the others.
5. Press Ctrl+C. It prints `TOUCH_THRESHOLD` and `RELEASE_THRESHOLD` lines to paste into the sketch, and warns about pads whose signal is too weak.
6. Paste, upload, then check with `run.bat --source serial`: each pad should turn blue when touched and only then.

The same numbers can be read without the tool: open the serial monitor, send `RAW`, and read the `V,` lines (nine raw values, then nine deltas).

If a pad is weak (delta under about three times the noise):

- MPR121: `MPR121_AUTOCONFIG` is on by default and picks the charge current per pad. If it is still weak, make the copper pad larger, or shorten and separate the wires.
- ESP32 touch pins: if the deltas are negative when you touch, set `ESP32_TOUCH_DIRECTION` to the other sign.
- If neighbours trigger together, raise `TOUCH_THRESHOLD` for those pads or add a grounded gap between pads.
- If touches flicker, raise `DEBOUNCE_TOUCH_SAMPLES` or `SMOOTHING_SHIFT` (slower but steadier).

Gesture timing lives in `app\kolam\config.py`: `HOLD_S` (0.7), `REST_S` (3.0), `TAP_MAX_S` (0.35), `DOUBLE_GAP_S` (0.40), `GROUP_S` (0.30). Microphone settings are in the same file: `ANSWER_END_SILENCE_S` (3.0) and `VAD_MIN_RMS` (raise it in a noisy room).

## Speech to text

faster-whisper on the GPU, English only, loaded from `models\whisper`.

**Model: `large-v3-turbo`, float16.** Measured on this laptop (RTX 3050 6 GB) with `app\bench_stt.py`: an 18-second answer, five runs per model after a warm-up, using exactly the settings the app uses.

| Model | Median | Worst | Word errors on the test clip | Under 3 s |
|---|---|---|---|---|
| small.en | 0.54 s | 0.57 s | 1 of 67 | yes |
| medium.en | 1.21 s | 1.24 s | 0 of 67 | yes |
| large-v3-turbo (float16) | 0.93 s | 1.16 s | 1 of 67 | yes |
| large-v3-turbo (int8_float16) | 0.88 s | 1.05 s | 1 of 67 | yes |

Every model meets the 3-second target with room to spare, so latency does not decide between them. In the dry run, large-v3-turbo transcribed 6-second answers in about 0.5 s.

Why large-v3-turbo: it is the largest model that is still fast here, and large Whisper models are generally the most robust to accents and room noise. That reason comes from published results, not from this benchmark. The test clip is synthetic speech, one clip, and the models differ by a single word on it ("a junction A" for "at junction A"; medium.en got it right). It cannot rank them for a real voice. If large-v3-turbo mishears the actual speaker, try `run.bat --stt-model medium.en`, or measure both on a real recording: every session saves `recording_NN.wav`, which `bench_stt.py --wav` accepts. `distil-large-v3` is listed in the benchmark script but was not downloaded or measured.

The first transcription after start-up is slow (several seconds), so the app does throwaway warm-up runs before the session begins.

Settings that serve "word for word":

- Temperature 0 with no fallback, and no carrying of text from one 30-second window to the next, so the model has no room to paraphrase.
- Nothing edits the text after Whisper. No spelling fix, no grammar fix, no re-punctuation. The only processing is joining segments and collapsing whitespace.
- Numbers are written as the words spoken ("lamp one", "zero point five amps"), not as digits, by blocking digit tokens in the decoder.
- Punctuation and capital letters are Whisper's own.

Re-run the measurement any time with `.venv\Scripts\python app\bench_stt.py` (add `--wav my.wav --text "what I said"` to test a real recording).

## Text to speech

**Voice: Piper `en_US-lessac-medium`**, played through sounddevice.

Measured with `app\compare_tts.py` on this laptop (CPU), time to synthesise a 3-second pad label and a 9-second question:

| Voice | Kind | Label | Question |
|---|---|---|---|
| Piper en_US-lessac-medium | neural | 0.09 s | 0.26 s |
| Piper en_US-lessac-high | neural, larger | 0.48 s | 1.36 s |
| Piper en_GB-cori-high | neural, larger | 0.51 s | 1.31 s |
| Windows Microsoft David Desktop | SAPI 5 | 0.03 s | 0.05 s |
| Windows Microsoft Zira Desktop | SAPI 5 | 0.03 s | 0.04 s |

Why Piper: the only Windows voices on this machine that a program can drive offline are the classic SAPI 5 "Desktop" voices (David, Zira), which are fast but have the flat, robotic sound of older synthesis. Windows 11's newer "Natural" Narrator voices are not available to SAPI programs. Piper is a neural voice and is widely judged much more natural. **That judgement was not made by ear here:** `compare_tts.py` writes one WAV per voice into `samples\`; listen to them and decide.

Why medium rather than high: about five times faster on the CPU, and the difference in sound is small. While other programs were loading the CPU, the high voices took 4 to 8 seconds for the question, which is a risk in a live demo. To try another voice: `run.bat --voice en_US-lessac-high` (download it first with `setup_models.py --bench`).

Speed does not affect pad labels either way: all labels, the question and the fixed prompts are synthesised once at start-up and played from memory. Only the read-back of an answer is synthesised on the spot, one sentence at a time.

Use the laptop microphone or a wired/USB microphone. A Bluetooth headset's own microphone switches Windows to a low-quality call mode.

## Tests

```
.venv\Scripts\python -m pytest tests            115 tests, about 3 seconds
.venv\Scripts\python app\dryrun.py              scripted run of the whole flow, about 2 minutes
wsl sh firmware/host_test/run_host_test.sh      firmware logic on a PC (needs g++)
```

What the unit tests cover:

- **Gesture detector**: double tap (once, on the second touch; not for slow, far-apart or different-pad taps; a held second tap does not also count as a hold), hold (exact time, independent of polling rate, once only, restarts when a neighbour blips), resting hand (does not block other pads, its release is ignored, a palm landing on several pads says nothing, a steadying hand does not block the other hand), multi-pad noise (sliding, back-and-forth, two-finger taps, constant chatter, duplicate and orphan events, 5000 random events).
- **State machine**: every transition, commands accepted only in the right state, gestures ignored while recording and after submit, "change the last sentence" replaces only the last sentence, empty recordings keep the previous answer, counters, timing and SHA-256 at submit.
- Command matching, plate validation, audit log and results.csv, serial parsing, the fake-board socket test, the voice-activity gate, the tuning helper.

### Dry run output

`app\dryrun.py` drives the station with a scripted pad simulator and a scripted microphone that plays synthetic speech as the student. The gesture detector, state machine, Piper voice, Whisper on the GPU, audit log and results.csv are the real ones. Sound output goes nowhere. It runs in real time.

Output of the last run, unedited (audit lines are cut at 230 characters by the script):

```
[   0.00] Loading the voice...
[   0.80] Loading speech recognition (first start takes a few seconds)...
[   6.11] Speech recognition: large-v3-turbo on cuda (float16)
[   6.11] Preparing pad labels...
[   0.00] STEP 1  the question is spoken
[   0.05]   PASS  state is Question while the question is read
[   2.05]   PASS  the station is speaking the question
[   2.05] STEP 2  double tap pad 5 while the question is still playing
[   2.34]   PASS  double tap spoke the label of pad 5
[   2.34]   PASS  state moved to Exploring
[   2.34]   PASS  the words spoken are the plate's label for pad 5
[   5.19] STEP 3  hold pad 9 for one second
[   5.69]   PASS  nothing is spoken after only 0.5 s
[   6.19]   PASS  hold spoke the label of pad 9, once
[   6.19] STEP 4  a new gesture interrupts speech: double tap pad 6 while label 9 is playing
[   6.19]   PASS  label 9 is still being spoken
[   6.48]   PASS  label 6 took over
[   9.33] STEP 5  resting hand on pads 7 and 8 for more than 3 s, then hold pad 2
[  12.67]   PASS  the resting hand itself spoke nothing
[  12.67]   PASS  pads 7 and 8 are marked as resting
[  13.67]   PASS  hold on pad 2 spoke its label although the hand is resting
[  16.64] STEP 6  noise: sliding over pads, two-finger taps, a single tap, a short press
[  21.23]   PASS  none of that spoke anything
[  21.23] STEP 7  voice command "answer", then a first answer ended by silence
[  21.30] student says: "Answer."
[  24.80]   PASS  saying answer started the recording
[  26.31] student says: "The lamps are connected in series."
[  31.77]   PASS  silence ended the recording and the state is Review
[  31.77]   transcript v1: "The lamps are connected in series."
[  31.77]   PASS  transcript v1 matches what was said, word for word
[  31.77]   PASS  the answer is being read back
[  40.53] STEP 8  voice command "start again", second answer ended with Space
[  40.61] student says: "Start again."
[  44.19]   PASS  start again opened a new recording
[  44.81] student says: "The two lamps are connected in parallel. If lamp one is removed, lamp two also goes out."
[  51.41]   PASS  Space ended the recording
[  51.41]   transcript v2: "The two lamps are connected in parallel. If lamp one is removed, lamp two also goes out."
[  51.41]   PASS  transcript v2 matches what was said, word for word
[  63.58] STEP 9  voice command "change the last sentence"
[  63.67] student says: "Change the last sentence."
[  68.66]   PASS  change the last sentence opened a recording
[  69.20] student says: "If lamp one is removed, lamp two stays lit."
[  75.52]   PASS  back in Review
[  75.52]   transcript v3: "The two lamps are connected in parallel. If lamp one is removed, lamp two stays lit."
[  75.52]   PASS  only the last sentence was replaced
[  87.42] STEP 10  voice command "repeat the question", interrupted by a label
[  87.52] student says: "Repeat the question."
[  89.80]   PASS  the question is spoken again
[  89.80]   PASS  still in Review with the answer unchanged
[  92.30]   PASS  labels still work during Review
[  94.55] STEP 11  something that is not a command
[  94.64] student says: "Banana milkshake."
[  96.81]   PASS  the station asks again instead of guessing
[  96.81]   PASS  still in Review
[ 104.47] STEP 12  voice command "submit"
[ 104.55] student says: "Submit."
[ 106.17]   PASS  submit finished the session
[ 106.20]   PASS  state is Submitted
[ 110.45]   PASS  pads do nothing after submission
[ 110.45] VERIFY  audit log and results.csv
[ 110.48]   PASS  exactly one final_answer line in the audit log
[ 110.48]   PASS  the logged SHA-256 is the SHA-256 of the final answer text
[ 110.48]   PASS  the final answer is the edited answer
[ 110.48]   PASS  three transcript versions were logged
[ 110.48]   PASS  each version records why it was made
[ 110.48]   PASS  gestures logged: 5, 9, 6, 2, then 1 (ignored while recording), 4, then 5 (ignored after submit)
[ 110.48]   PASS  labels spoken: pads 5, 9, 6, 2, 4
[ 110.48]   PASS  states visited in the expected order
[ 110.48]   PASS  speech was interrupted by gestures (question, label 9, repeated question)
[ 110.48]   PASS  every touch and release the simulator made is in the log (26 touches, 26 releases)
[ 110.48]   PASS  audit sequence numbers have no gaps
[ 110.48]   PASS  the three recordings were saved next to the log
[ 110.50]   PASS  results.csv has a row for this session
[ 110.50]   PASS  results.csv: 5 labels heard, 2 edits
[ 110.50]   PASS  results.csv carries the same SHA-256
[ 110.50]   PASS  results.csv: time from question start to submit = 106.2 s
[ 110.50]   speech-to-text latency for the three recordings: [0.518, 0.57, 0.512] s  (model large-v3-turbo, cuda)

----- results.csv (last row) -----
session_id,submitted_at_utc,plate,time_to_submit_s,labels_heard,edits,answer_sha256
20261219-184941-d364,2026-12-19T13:21:27.410+00:00,sample_plate.json,106.172,5,2,6712cf1cf356fe8e6a94bf5ebe44287cdb6b2b5e0803ce292eca952c471c99ab

----- audit log: C:\dev\Kolam\dryrun_output\sessions\20261219-184941-d364\audit.jsonl (135 lines), touch/release lines left out below -----
   1    0.000  session_start          {"plate_title": "SAMPLE plate for tests and dry runs (not a real exam plate)", "input_source": "scripted-simulator", "stt_model": "large-v3-turbo", "stt_device": "cuda", "tts_voice": "en_US-lessac-medium"}
   2    0.000  state                  {"from": null, "to": "Question", "phase": ""}
   3    0.000  speak                  {"speech": "question", "text": "Question. This is a sample circuit. A battery, a switch and two lamps are connected. Are the two lamps connected in series or in parallel, and what happens to lamp two if lamp one is removed? Exp...
   7    2.266  gesture                {"gesture": "double_tap", "pad": 5}
   8    2.266  state                  {"from": "Question", "to": "Exploring", "phase": ""}
   9    2.266  speak                  {"speech": "label", "text": "Lamp one, on the first branch", "tag": "label#2", "pad": 5}
  10    2.281  speech_end             {"tag": "question#1", "completed": false}
  12    4.422  speech_end             {"tag": "label#2", "completed": true}
  14    5.891  gesture                {"gesture": "hold", "pad": 9}
  15    5.891  speak                  {"speech": "label", "text": "Junction A, where the wire splits into two branches", "tag": "label#3", "pad": 9}
  20    6.406  gesture                {"gesture": "double_tap", "pad": 6}
  21    6.406  speak                  {"speech": "label", "text": "Lamp two, on the second branch", "tag": "label#4", "pad": 6}
  22    6.422  speech_end             {"tag": "label#3", "completed": false}
  24    8.578  speech_end             {"tag": "label#4", "completed": true}
  28   13.391  gesture                {"gesture": "hold", "pad": 2}
  29   13.391  speak                  {"speech": "label", "text": "Wire along the bottom, returning to the battery", "tag": "label#5", "pad": 2}
  33   15.891  speech_end             {"tag": "label#5", "completed": true}
  64   23.000  utterance              {"text": "Answer.", "seconds": 1.32, "command": "answer", "state": "Exploring"}
  65   23.016  command                {"name": "answer", "source": "voice", "state": "Exploring"}
  66   23.016  state                  {"from": "Exploring", "to": "Answering", "phase": "prompt"}
  67   23.016  speak                  {"speech": "prompt", "text": "Speak your answer after the beep.", "tag": "rec_prompt#6"}
  68   24.594  speech_end             {"tag": "rec_prompt#6", "completed": true}
  69   24.594  state                  {"from": "Answering", "to": "Answering", "phase": "recording"}
  70   24.781  recording_started      {"mode": "full"}
  72   25.906  gesture                {"gesture": "hold", "pad": 1}
  73   25.906  gesture_ignored        {"pad": 1, "kind": "hold", "state": "Answering"}
  75   31.234  recording_ended        {"reason": "silence", "seconds": 6.36}
  76   31.234  state                  {"from": "Answering", "to": "Answering", "phase": "transcribing"}
  77   31.750  recording_transcribed  {"text": "The lamps are connected in series.", "seconds": 6.36, "stt_latency_s": 0.518, "mode": "full", "wav": "recording_01.wav"}
  78   31.750  transcript_version     {"version": 1, "cause": "answer", "text": "The lamps are connected in series.", "heard": "The lamps are connected in series."}
  79   31.750  state                  {"from": "Answering", "to": "Review", "phase": ""}
  80   31.750  speak                  {"speech": "readback", "text": "You said: The lamps are connected in series. Say submit, start again, change the last sentence, or repeat the question.", "tag": "readback#7"}
  81   39.766  speech_end             {"tag": "readback#7", "completed": true}
  82   42.406  utterance              {"text": "Start again.", "seconds": 1.44, "command": "start_again", "state": "Review"}
  83   42.406  command                {"name": "start_again", "source": "voice", "state": "Review"}
  84   42.406  transcript_discarded   {"version": 1, "edits": 1}
  85   42.406  state                  {"from": "Review", "to": "Answering", "phase": "prompt"}
  86   42.406  speak                  {"speech": "prompt", "text": "Speak your answer after the beep.", "tag": "rec_prompt#8"}
  87   43.984  speech_end             {"tag": "rec_prompt#8", "completed": true}
  88   43.984  state                  {"from": "Answering", "to": "Answering", "phase": "recording"}
  89   44.187  recording_started      {"mode": "full"}
  90   50.781  key                    {"name": "space", "state": "Answering"}
  91   50.797  state                  {"from": "Answering", "to": "Answering", "phase": "transcribing"}
  92   50.828  recording_ended        {"reason": "space", "seconds": 6.54}
  93   51.391  recording_transcribed  {"text": "The two lamps are connected in parallel. If lamp one is removed, lamp two also goes out.", "seconds": 6.54, "stt_latency_s": 0.57, "mode": "full", "wav": "recording_02.wav"}
  94   51.391  transcript_version     {"version": 2, "cause": "start_again", "text": "The two lamps are connected in parallel. If lamp one is removed, lamp two also goes out.", "heard": "The two lamps are connected in parallel. If lamp one is removed, lamp two also...
  95   51.391  state                  {"from": "Answering", "to": "Review", "phase": ""}
  96   51.391  speak                  {"speech": "readback", "text": "You said: The two lamps are connected in parallel. If lamp one is removed, lamp two also goes out. Say submit, start again, change the last sentence, or repeat the question.", "tag": "readback#9"}
  97   62.828  speech_end             {"tag": "readback#9", "completed": true}
  98   66.187  utterance              {"text": "Change the last sentence", "seconds": 2.19, "command": "change_last_sentence", "state": "Review"}
  99   66.187  command                {"name": "change_last_sentence", "source": "voice", "state": "Review"}
 100   66.187  state                  {"from": "Review", "to": "Answering", "phase": "prompt"}
 101   66.187  speak                  {"speech": "prompt", "text": "Say the new last sentence after the beep.", "tag": "rec_prompt#10"}
 102   68.469  speech_end             {"tag": "rec_prompt#10", "completed": true}
 103   68.469  state                  {"from": "Answering", "to": "Answering", "phase": "recording"}
 104   68.672  recording_started      {"mode": "last_sentence"}
 105   74.984  recording_ended        {"reason": "silence", "seconds": 6.09}
 106   74.984  state                  {"from": "Answering", "to": "Answering", "phase": "transcribing"}
 107   75.484  recording_transcribed  {"text": "If lamp one is removed, lamp two stays lit.", "seconds": 6.09, "stt_latency_s": 0.512, "mode": "last_sentence", "wav": "recording_03.wav"}
 108   75.500  transcript_version     {"version": 3, "cause": "change_last_sentence", "text": "The two lamps are connected in parallel. If lamp one is removed, lamp two stays lit.", "heard": "If lamp one is removed, lamp two stays lit.", "replaced_sentence": "If la...
 109   75.500  state                  {"from": "Answering", "to": "Review", "phase": ""}
 110   75.500  speak                  {"speech": "readback", "text": "You said: The two lamps are connected in parallel. If lamp one is removed, lamp two stays lit. Say submit, start again, change the last sentence, or repeat the question.", "tag": "readback#11"}
 111   86.656  speech_end             {"tag": "readback#11", "completed": true}
 112   89.797  utterance              {"text": "Repeat the question", "seconds": 1.83, "command": "repeat_question", "state": "Review"}
 113   89.797  command                {"name": "repeat_question", "source": "voice", "state": "Review"}
 114   89.797  speak                  {"speech": "question", "text": "Question. This is a sample circuit. A battery, a switch and two lamps are connected. Are the two lamps connected in series or in parallel, and what happens to lamp two if lamp one is removed? Say...
 116   92.000  gesture                {"gesture": "hold", "pad": 4}
 117   92.000  speak                  {"speech": "label", "text": "Battery, positive terminal", "tag": "label#13", "pad": 4}
 118   92.031  speech_end             {"tag": "repeat#12", "completed": false}
 120   93.797  speech_end             {"tag": "label#13", "completed": true}
 121   96.797  utterance              {"text": "Banana milkshake.", "seconds": 1.62, "command": null, "state": "Review"}
 122   96.797  speak                  {"speech": "prompt", "text": "Sorry, I did not catch that. Say submit, start again, change the last sentence, or repeat the question.", "tag": "unknown#14"}
 123  103.719  speech_end             {"tag": "unknown#14", "completed": true}
 124  106.172  utterance              {"text": "Submit", "seconds": 1.32, "command": "submit", "state": "Review"}
 125  106.172  command                {"name": "submit", "source": "voice", "state": "Review"}
 126  106.172  state                  {"from": "Review", "to": "Submitted", "phase": ""}
 127  106.172  final_answer           {"text": "The two lamps are connected in parallel. If lamp one is removed, lamp two stays lit.", "sha256": "6712cf1cf356fe8e6a94bf5ebe44287cdb6b2b5e0803ce292eca952c471c99ab", "version": 3, "elapsed_s": 106.172, "labels_heard": ...
 128  106.172  result_written         {"file": "C:\\dev\\Kolam\\dryrun_output\\results.csv", "session_id": "20261219-184941-d364", "submitted_at_utc": "2026-12-19T13:21:27.410+00:00", "plate": "sample_plate.json", "time_to_submit_s": 106.172, "labels_heard": 5, "ed...
 129  106.172  speak                  {"speech": "prompt", "text": "Your answer has been submitted. Thank you.", "tag": "submitted#15"}
 130  108.687  speech_end             {"tag": "submitted#15", "completed": true}
 132  110.156  gesture                {"gesture": "hold", "pad": 5}
 133  110.172  gesture_ignored        {"pad": 5, "kind": "hold", "state": "Submitted"}
 135  110.453  session_end            {"reason": "app closed", "state": "Submitted"}

47 of 47 checks passed.
```

## Known limits

- **No real hardware yet.** See the status table. The first hour with the board should go to wiring, `tune.py`, and checking that each pad reports its own number.
- **No human voice yet.** Speech recognition was measured on synthetic speech, which is cleaner than a person at a laptop microphone. Accents, quiet speech and room noise will cost accuracy. Run `check_audio.py` and one full practice session with the real speaker before filming.
- **Whisper is not a perfect verbatim recorder.** It tends to drop "um", stutters and false starts, and it chooses the punctuation. Nothing after Whisper rewrites the text, but Whisper itself can smooth speech.
- **"Change the last sentence" relies on Whisper's full stops.** If the answer came out as one sentence, the whole answer is replaced.
- **An answer ends after 3 seconds of silence.** A student who pauses longer to think is cut off and has to use "change the last sentence" or "start again". Raise `ANSWER_END_SILENCE_S`, or tell students Space ends it and set a long timeout.
- **No talking over the station.** The microphone is ignored while the station speaks and for 0.45 s after, so that it never hears itself. A command said during the read-back is not heard; wait for it to finish, or use the keys.
- **Commands are matched on short utterances only** (six words or fewer), so thinking aloud does not trigger them. An unclear command gets "Sorry, I did not catch that".
- **Loudspeakers in a loud room** can still cause false "did not catch that" prompts. Headphones for the student avoid this.
- **A hand laid down slowly, one finger at a time, speaks the last pad it lands on,** because that pad was then held alone for 0.7 s. So does a single finger that simply rests on one pad. This follows the gesture rule as specified.
- **Double tap is strict.** If another pad changes between the two taps, it does not count. Crosstalk between pads will therefore break double taps; fix it in the thresholds. Hold is more forgiving: it restarts its 0.7 s after a neighbour blips.
- **Keyboard simulator:** many keyboards cannot report certain three-key combinations, so resting-hand tests with keys can miss a key.
- **The audit log is append-only by design, not tamper-proof.** Nothing signs it. The SHA-256 proves the final answer text was not altered only if the hash is also kept somewhere else (results.csv, or read out on camera).
- **One plate, one question, no grading.** The answer key is loaded and ignored.
- **Start-up takes a few seconds** while the models load and the labels are prepared.
- **Windows only** as written (sound devices, DPI handling, run.bat).

## Layout

```
app\run.py              the station
app\dryrun.py           scripted end-to-end run
app\setup_models.py     one-time model download
app\check_audio.py      sound check
app\bench_stt.py        speech-to-text latency measurement
app\compare_tts.py      voice comparison
app\tune.py             threshold tuning with RAW mode
app\kolam\              gestures, machine, controller, listener, stt, tts, ui, sources, audit, plate, config
firmware\kolam_pads\    the sketch
firmware\host_test\     PC test of the sketch against a simulated MPR121
plates\                 plate files
tests\                  unit tests and the sample plate
```
