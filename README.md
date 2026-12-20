<p align="center">
  <img src="docs/kolam-banner.svg" alt="Kolam: read a circuit with your fingers, answer with your voice. Nine pads, one talk key, zero cloud." width="100%">
</p>

<p align="center">
  <img alt="Python 3.11" src="https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white">
  <img alt="Windows" src="https://img.shields.io/badge/platform-Windows-0078D4">
  <img alt="Fully offline" src="https://img.shields.io/badge/cloud-none-2ea043">
  <img alt="No language model in the formatter" src="https://img.shields.io/badge/formatter-rules%2C%20no%20LLM-f2cc60">
  <img alt="238 unit tests pass" src="https://img.shields.io/badge/unit%20tests-238%20pass-2ea043">
  <img alt="Tested on the real board with a human voice" src="https://img.shields.io/badge/real%20board%20%26%20human%20voice-tested-2ea043">
</p>

# Kolam

> **An exam station for reading a tactile circuit diagram by touch and answering by voice.**

A student who cannot see the page puts their hands on a 3D-printed plate. Nine capacitive pads sit under the plate in a 3x3 grid. A deliberate gesture on a part of the diagram speaks its name. The student has exactly two inputs: the pads, and one talk key (hold Space to talk, release to stop). Everything else is done by voice: hearing the question, dictating the answer line by line, changing a line, and submitting. Each answer line is kept twice: the transcript word for word, and an exam-format version (R₂, ×, Ω, brackets) made from it by fixed rules that change notation and layout only. Everything is logged.

Team: Sanchita Sunil and Tanisha Mathur

## ✋ 🎙️ 📝 The idea in three moves

| | Move | What happens |
|:-:|---|---|
| ✋ | **Touch** | Double tap a part of the raised diagram, or hold it still, and the station says what it is. A resting hand says nothing. |
| 🎙️ | **Talk** | Hold Space and speak. That one key is the only key. "List the parts", "start answer", "change line two", "submit". |
| 📝 | **Answer** | Every line is kept twice: the words exactly as said, and the same line in exam notation. Nothing is added, removed or corrected. |

<p align="center">
  <img src="docs/talk-to-answer.svg" alt="Animation: the Space key is held, the banner turns red and says LISTENING, the spoken words appear as the transcript, then the same line appears in exam notation and the station asks if the grouping is right." width="100%">
</p>
<p align="center"><sub>An illustration of the flow, not a screen recording.</sub></p>

## 🔲 Under the student's fingers

Nine pads sit under the plate. Pad 1 is bottom left, pad 9 is top right, the same layout as a number pad. For the plate in this repo (`plates/kolam_plate1_circuit.json`, a 12 V series-parallel circuit):

| | left | middle | right |
|:-:|:-:|:-:|:-:|
| **top** | **7** · Key, closed | **8** · R₁, 4 Ω | **9** · Ammeter |
| **middle** | **4** · Battery, 12 V | **5** · R₂, 6 Ω | **6** · Junction A |
| **bottom** | **1** · Junction B | **2** · R₃, 3 Ω | **3** · Wire from A to R₃ |

Nothing about a plate is built into the app. Every spoken word comes from the plate file.

## 🧭 A session, start to finish

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Question
    Question --> Exploring: question read, or first pad touched
    Exploring --> Answering: say start answer
    Answering --> Review: say done
    Review --> Answering: say start answer
    Review --> Submitted: say submit, then yes
    Submitted --> [*]
```

Pads speak in every one of these states. So do "read the question", "list the parts", "time" and "help".

## 🔀 What happens to every sentence

```mermaid
flowchart TD
    A(["Hold Space and speak"]) --> B["Speech to text, on the laptop's GPU"]
    B --> C{"Is the WHOLE utterance a command?<br/>six words or fewer, match 85 or more"}
    C -- "yes" --> D["Short high tone, run the command"]
    D --> D2{"Submit, start again or delete?"}
    D2 -- "yes" --> D3["Ask for a spoken yes.<br/>Anything else cancels"]
    C -- "no, while answering" --> E["Dictation.<br/>Store the transcript, untouched"]
    C -- "no, anywhere else" --> X["Low tone.<br/>Sorry, I didn't catch that"]
    E --> F["Formatter: notation and layout only"]
    F --> G{"Same content, same order,<br/>nothing added?"}
    G -- "yes" --> H["Keep the formatted line"]
    G -- "no" --> I["Use the transcript as the line.<br/>Log formatter_fallback"]
    H --> J{"Was the grouping a guess?"}
    J -- "yes" --> K["Read back and ask: Is that right?"]
    J -- "no" --> L["Read back in maths speech"]
```

## 🧪 Honest status: what has and has not been tested

Read this before relying on anything.

| Part | Status |
|---|---|
| Whole flow on the real board with a human voice | Run once from question to submitted answer, with the audit log written: ESP32-S3 touch pins, foil pads under the printed plate, commands and answer spoken by a person (a sighted tester wearing a blindfold). **One tester, one plate, no blind users yet** |
| Gesture detector, state machine, command grammar, answer formatter and its safety check, plate loading, audit log | Unit tested, 238 tests pass |
| Whole voice-controlled flow with the simulator | Scripted dry run passes, 52 of 52 (output below), with the spoken text injected in place of the microphone. The same script with synthetic speech played through the real push-to-talk listener and Whisper (`dryrun.py --audio`) passed 53 of 53; in one of two runs Whisper heard "Start answer" as "Tartanser" and the fuzzy match still took it as the command. No human |
| Camera window | Run through a whole session with simulated key presses (talk key, pads, F2 and Esc confirms, `--keys`) with no errors, and the text of the LISTENING banner and the ANSWER and TRANSCRIPT panels was read back from the widgets. The window was on screen for the one real-board session (first row). Nobody has gone through the layout item by item or at other screen sizes |
| Microphone and speaker | Opened on this laptop; `check_audio.py` spoke through the default output and recorded 4 s from the default microphone without errors. In the one real-board session (first row) a person spoke into the laptop microphone and listened to the spoken replies. Only this laptop's default microphone and output were used |
| Speech to text | Measured on the GPU with synthetic speech. With a human voice: one full session by one tester (first row). No accuracy figures for human speech, and no other voices, accents or rooms |
| Earcons, louder / softer, faster / slower | Code paths run in the dry run with sound going nowhere. The earcons played during the one real-board session (first row). **Louder / softer and faster / slower have not been confirmed by ear** |
| Firmware | Compiles for Uno + MPR121, ESP32 + MPR121 and ESP32 touch pins. Its logic passes 33 checks on a PC against a simulated MPR121. Run on one real board, an ESP32-S3 on its own touch pins. **The MPR121 builds have never run on a real board** |
| Serial path in the app | Tested against a fake board over a local socket (events, CAL, unplug, reconnect). Used with the real ESP32-S3 for the full session in the first row. Unplug and reconnect not tried on real hardware |
| Thresholds through 3 mm PLA | **Tuned once** on the real plate with the ESP32-S3: touch 2500, release 1250 on every pad. The margins are thin: pressing one pad moved another by up to 2320, and the weakest real touch measured 2810. Other plates, wiring or rooms need tuning again (see Tuning) |
| `app/tune.py` | Parsing and threshold suggestion unit tested. The `--guided` and `--verify` modes were run against the real board: verify reported the right pad for 8 of 9 on the first run and 9 of 9 on the second. Those two modes have no unit tests |
| The real plate file | `plates/kolam_plate1_circuit.json` loads and was used for the window run. The dry run and the tests use `tests/fixtures/sample_plate.json`, a made-up stand-in |

## ⚙️ Setup (once)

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

## ▶️ Run

```
run.bat                              keyboard simulator
run.bat --source serial              pads from the board, port found automatically
run.bat --source serial --port COM5
run.bat --plate tests\fixtures\sample_plate.json     try it before the real plate file exists
```

Other options: `--time-limit MINUTES` (the student hears the time left when they say "time"), `--keys` (single keys stand in for the spoken commands; accessibility fallback, off by default), `--fullscreen`, `--mic N`, `--speaker N`, `--list-devices`.

Before filming, run the sound check. It speaks one sentence, listens for four seconds and prints what it heard:

```
.venv\Scripts\python app\check_audio.py
```

### How a session goes

The student uses the pads and **one key: hold Space to talk, release to stop.** A rising tone means the microphone is open, a falling tone that it has closed. A short high tone means a command was recognised; a low tone means nothing was understood.

1. **Question.** The station reads the question, then a short reminder of the gestures and the talk key.
2. **Exploring.** A label is spoken only on a deliberate gesture:
   - **double tap** a pad, or
   - **hold** one pad for 0.7 s while no other pad changes.

   A pad held longer than 3 s is treated as a resting hand and ignored. Fingers that land together (within 0.3 s) are a hand arriving, not a gesture. A new gesture cuts off whatever is being spoken. Pads work in every state. A pad touched while the talk key is held is spoken after the key is released.
3. **Answering.** Say **"start answer"**. From then on, whatever is said during a talk is dictation, unless the whole of it is a command. Each talk is read back in maths speech ("Line 1: V equals I times R"). Talks continue the same line until **"new line"** (or "next step").
4. **Review.** Say **"done"**. The whole answer is read back, then: "Say submit, or say change line and its number."
5. **Submitted.** Say **"submit"**, then **"yes"**. The answer, its SHA-256 and the timings are written.

### 🗣️ What the student can say

An utterance is a command only if **all** of it is the command: lower-cased, punctuation stripped, "please" and "kolam" dropped, six words or fewer, matching exactly or closely (rapidfuzz ratio 85 or more; phrases under six letters such as "done" and "stop" must match exactly). "Submit" is a command. "So I submit that R is six ohms" is dictation.

| Say | What happens |
|---|---|
| read the question / repeat question | The question is read again |
| list the parts | Every part with its position: "Top left: ... Top middle: ..." |
| start answer / answer | Go to Answering |
| new line / next step | Start a new answer line (also works as a cue inside dictation) |
| read back / read my answer | The answer, line by line, in maths speech |
| change line N / change the last line | The next talk replaces that line, and the new line is read back |
| delete line N / delete the last line | Asks yes or no, then deletes |
| start again | Asks yes or no, then clears the answer |
| done / finish answer | Go to Review; everything is read back |
| submit | Asks "Submit your answer? Say yes to submit, or no to keep working." |
| time | Time used, and time left if a limit is set |
| help / what can I say | The commands valid right now |
| louder / softer / slower / faster | Speech volume and rate |
| stop | Stops speech at once (so does pressing the talk key) |

Submit, start again and delete need a spoken **yes**. Anything other than yes cancels. Outside Answering, an utterance that is not a command gets: "Sorry, I didn't catch that. Say help to hear what you can say."

### 📝 The answer: transcript and exam format

Every answer line is stored twice:

- **transcript**: the exact text from the speech recogniser, untouched.
- **formatted**: derived from the transcript by `app\kolam\formatter.py`.

The formatter follows the rule a human scribe follows: it changes **notation and layout only**. It never adds, removes, corrects, completes, computes, reorders or hints. It is rule-based, deterministic and offline; there is no language model in it. `FORMATTER_VERSION` is logged with every session and every line.

| Said | Written |
|---|---|
| twelve, two point five | 12, 2.5 |
| R one, R1, r 1 | R₁ (any capital letter followed by a number) |
| plus, minus, times / into / multiplied by | +, −, × |
| divided by / over, equals / is equal to | /, = |
| squared, cubed, square root of | ², ³, √( ) |
| one by R | 1/R |
| open bracket, close bracket | ( ) |
| ... the whole squared; ... all over ... | ( ... )², ( ... ) / ( ... ) |
| six ohms, twelve volts, two amps / amperes, three watts | 6 Ω, 12 V, 2 A, 3 W (only after a number or symbol) |
| therefore (first word of the line) | ∴ |

Only "um", "uh", "er" and an immediately repeated word ("the the") are removed. Every other word stays, including "so" and "then". Operator words are only turned into signs between things that are numbers or symbols, so "the current splits into two branches" stays a sentence. Plain sentences are kept as said, with a capital letter and a full stop.

**Safety net.** After formatting, both the transcript and the formatted line are reduced to their content tokens (notation differences removed) and the two sequences must be identical, in order. If they are not, or the formatter fails, the transcript itself is used for that line and a `formatter_fallback` event is logged. This runs on every line at run time and in the tests.

**Ambiguity.** If "divided by" has a plus or minus on either side and no grouping words were said, the formatter does not guess silently. It writes the most common reading (everything before, over everything after, within the run of maths, which ends at words such as "and", "then", "we do"), marks the line ambiguous, and the read-back asks: "I wrote: R 2 times R 3, all over, R 2 plus R 3. Is that right? Say yes, or say the line again." The reply is logged.

Example:

```
transcript  So to find the total resistance of R two and R three we do R two into R three divided by R two
            plus R three and then add it with R one to get the total resistance of the circuit.
formatted   So to find the total resistance of R₂ and R₃ we do (R₂ × R₃) / (R₂ + R₃) and then add it with R₁
            to get the total resistance of the circuit.        [ambiguous grouping, asked in read-back]
```

### Keys

| Key | Who | Does |
|---|---|---|
| 1 to 9 | student | Pads, simulator only. Hold the key to hold the pad. The number pad has the same layout as the plate |
| Space | student | The talk key: hold to talk, release to stop |
| F2 | invigilator | New session. Press twice within 3 seconds |
| F5 | invigilator | Recalibrate the board (serial only; hands off the plate). Press twice |
| Esc | invigilator | Quit. Press twice |
| F11 | invigilator | Full screen |

With `--keys` only: Q read the question, L list the parts, Enter start answer, W new line, B read back, C change the last line, X delete the last line, A start again, D done, S submit, T time, H help, Y yes, N no, + louder, − softer, ] faster, [ slower, . stop. Each key is handled exactly as if its phrase had been spoken.

### The window

For the camera: the five states with the current one lit, a banner that turns red and says **LISTENING** while Space is held (otherwise it shows the last text heard), the 3x3 grid, **ANSWER** (the formatted lines, large) with **TRANSCRIPT (word for word)** below it (smaller), and a footer with the timer, labels heard and edits.

- blue pad: being touched
- grey pad: resting hand
- yellow pad: its label is being spoken (the label text is shown under the grid)

## 🧾 What gets written

**`sessions\<session id>\audit.jsonl`**: one JSON object per line, appended and flushed to disk as it happens, never rewritten. Each line has a sequence number, a UTC timestamp and seconds since session start. Events:

| Event | Meaning |
|---|---|
| `session_start` | Plate file and its SHA-256, question, labels, gesture settings, speech models |
| `touch`, `release` | Every pad change |
| `gesture`, `label_queued` | Double tap or hold detected; a label held back because the talk key was down |
| `speak`, `speech_end` | Everything the station said (labels carry the pad number), and whether it finished or was interrupted |
| `talk_start`, `talk_end`, `utterance` | Each hold of the talk key, and what was heard: text, length, speech-to-text latency, WAV file name |
| `command`, `command_ignored`, `not_understood`, `nothing_heard` | What the utterance was taken as |
| `confirm` | The reply to a yes / no question, and whether it confirmed |
| `answer_line` | Each line written: line number, why (dictation, continued, change), `transcript`, `formatted`, ambiguous, fallback, formatter version |
| `formatter_fallback` | The safety check failed for a line, so the transcript was used |
| `ambiguity_answer` | The reply to "Is that right?" |
| `line_replaced`, `line_deleted`, `answer_cleared` | Edits, with the text that was removed |
| `final_answer` | Every line with `transcript` and `formatted`, the SHA-256, formatter version, ambiguous lines and whether each was confirmed, time, labels heard, edits |
| `tts_adjust`, `key` | Volume or rate changes; `--keys` key presses |
| `state`, `source_status`, `error`, `session_end` | State changes, board connection, problems |

Each talk is saved next to the log as `talk_NNN.wav`.

The SHA-256 covers both versions of every line. It is the hash of the UTF-8 JSON of the `lines` list, keys sorted, no spaces:

```
.venv\Scripts\python -c "import json,sys,hashlib; r=[json.loads(l) for l in open(sys.argv[1],encoding='utf-8')]; f=[x for x in r if x['event']=='final_answer'][0]; print(hashlib.sha256(json.dumps(f['lines'],ensure_ascii=False,separators=(',',':'),sort_keys=True).encode()).hexdigest()==f['sha256'])" sessions\<id>\audit.jsonl
```

**`results.csv`**: one row per submitted session: `session_id, submitted_at_utc, plate, time_to_submit_s, labels_heard, edits, answer_sha256, formatter_version, answer_formatted, answer_transcript` (lines separated by a line break inside the cell). Time runs from the moment the question starts to the moment of submit. Edits counts lines changed, lines deleted and "start again". A results.csv written by the earlier version has other columns; it is renamed to `results-before-<time>.csv`, untouched, and a new file is started.

<details>
<summary><b>🔌 Hardware: boards, wiring, flashing, serial protocol (click to open)</b></summary>

## 🔌 Hardware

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

### Wiring C: ESP32-S3 touch pins (the board this was tested on)

| Pad | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| GPIO | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |

Every pin in `PAD_TO_GPIO` must have a pad wired to it: on the S3 one unconnected touch pin never finishes measuring and freezes the readings of all nine. An S3 dev board has two USB sockets. On the native USB socket, build with "USB CDC On Boot" enabled; on the UART socket, build with it disabled. With the wrong setting the upload works but the board is silent.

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

</details>

<details>
<summary><b>🎚️ Tuning the touch thresholds through the plate</b></summary>

## 🎚️ Tuning thresholds through the plate

Every threshold is a constant at the top of the sketch. The ESP32-S3 values (touch 2500, release 1250) were tuned once on one plate; the others are guesses. 3 mm of PLA makes the signal small, so expect to change them.

The quickest way is `.venv\Scripts\python app\tune.py --guided --port COM5`: it asks for each pad in turn and prints that pad's own delta and the largest delta on any other pad while it was held. Pick a touch threshold between the two, release at half of it, upload, then run `app\tune.py --verify --port COM5` for a pass/fail table. The steps below are the manual way.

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

</details>

<details>
<summary><b>👂 Speech to text: models and measured latency</b></summary>

## 👂 Speech to text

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

</details>

<details>
<summary><b>🔊 Text to speech: voices compared</b></summary>

## 🔊 Text to speech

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

</details>

## ✅ Tests

```
.venv\Scripts\python -m pytest tests            238 tests, about 3 seconds
.venv\Scripts\python app\dryrun.py              scripted voice-controlled session, text injected, about 20 seconds
.venv\Scripts\python app\dryrun.py --audio      the same through the real listener and Whisper (GPU)
wsl sh firmware/host_test/run_host_test.sh      firmware logic on a PC (needs g++)
```

What the unit tests cover:

- **Gesture detector**: double tap, hold, resting hand, multi-pad noise (unchanged).
- **Formatter**: the worked example above; number words, subscripts, operators, units, brackets, "the whole" and "all over"; the ambiguity flag; plain sentences left alone; nothing corrected or computed; read-back speech contains no raw symbols; the no-additions check rejects added, removed, reordered, corrected and "fixed" content; a deliberately broken formatter falls back to the transcript.
- **Commands**: every command exact and fuzzy, "please" and "kolam" dropped, line numbers as words, digits, ordinals and mishearings; long utterances and near-misses such as "one" and "top" are not commands.
- **State machine**: the whole flow; pads in every state; long utterances with a command word are dictation in Answering; yes / no confirms for submit, start again and delete, and that anything but yes cancels; change and delete line; ambiguity question and its three replies; fallback logging; hash, time, help, volume and rate.
- Plate validation, audit log and results.csv, serial parsing, the fake-board socket test, the voice-activity gate, the tuning helper.

<details>
<summary><b>📜 Full dry run output, unedited (about 200 lines)</b></summary>

### Dry run output

`app\dryrun.py` drives the station with a scripted pad simulator and a scripted talk key. What the student "says" is injected as text, as if the recogniser had heard exactly that; the gesture detector, command grammar, state machine, formatter, Piper voice, audit log and results.csv are the real ones. Sound output goes nowhere. With `--audio` the text is spoken by a synthetic voice into the real push-to-talk listener and transcribed by Whisper.

Output of the last run without `--audio`, unedited (audit lines are cut at 260 characters by the script):

```
[   0.02] Loading the voice...
[   0.00] STEP 1  the question is read; the student asks for it again and for the parts
[   0.06]   PASS  state is Question while the question is read
[   0.06]   PASS  the station is speaking the question
[   0.06] student holds the talk key and says: "read the question"
[   0.41]   PASS  'read the question' is a command: the question is read again
[   0.41] student holds the talk key and says: "list the parts"
[   0.75]   PASS  'list the parts' is answered
[   0.75] STEP 2  pads: double tap 5, hold 9
[   1.06]   PASS  double tap spoke pad 5
[   1.06]   PASS  the words spoken are the plate's label for pad 5
[   3.06]   PASS  hold spoke pad 9
[   3.67] STEP 3  'start answer', with a pad double tapped while the talk key is held
[   3.67] student holds the talk key and says: "start answer"
[   4.62]   PASS  a pad touched while the microphone is open is not spoken yet
[   4.95]   PASS  'start answer' moved the state to Answering
[   4.95]   PASS  the queued pad 6 was spoken after the talk key was released
[   4.95] STEP 4  line 1 (grouping is ambiguous, so the station asks), then yes
[   4.95] student holds the talk key and says: "R two and R three are in parallel so R two into R three divided by R two plus R three is three ohms"
[   5.31]   PASS  line 1: the transcript is what was said, word for word
[   5.31]   PASS  line 1 formatted: R₂ and R₃ are in parallel so (R₂ × R₃) / (R₂ + R₃) is 3 Ω.
[   5.31]   PASS  line 1 is marked ambiguous and the station is waiting for yes or the line again
[   5.31] student holds the talk key and says: "yes"
[   5.67]   PASS  'yes' confirmed the grouping and was not added to the answer
[   5.67] STEP 5  'new line', then line 2, which contains the word 'submit' and is still dictation
[   5.67] student holds the talk key and says: "new line"
[   6.00] student holds the talk key and says: "so I submit that the total is four ohms plus two ohms equals six ohms"
[   6.34]   PASS  a long utterance containing 'submit' is dictation: still Answering, two lines
[   6.34]   PASS  line 2 formatted: So I submit that the total is 4 Ω + 2 Ω = 6 Ω.
[   6.34] STEP 6  a pad while answering, an empty talk, then 'change line one'
[   6.67]   PASS  pads still speak while Answering
[   7.47] student holds the talk key and says: ""
[   7.83]   PASS  an empty talk changes nothing
[   7.83] student holds the talk key and says: "change line one"
[   8.19]   PASS  the station is waiting for the new line 1
[   8.19] student holds the talk key and says: "R two and R three are in parallel so R two times R three all over R two plus R three is two ohms"
[   8.55]   PASS  line 1 was replaced, line 2 untouched
[   8.56]   PASS  'all over' made the grouping explicit: not ambiguous; one edit counted
[   8.56] STEP 7  'done', 'submit' then 'no' (cancel), an unknown phrase, 'submit' then 'yes'
[   8.56] student holds the talk key and says: "done"
[   8.91]   PASS  'done' moved to Review and the answer is read back
[   8.91] student holds the talk key and says: "submit"
[   9.26]   PASS  'submit' asks for yes or no first
[   9.26] student holds the talk key and says: "no"
[   9.61]   PASS  'no' cancelled the submit
[   9.61] student holds the talk key and says: "what do I do now"
[   9.95]   PASS  an unknown phrase in Review changes nothing
[   9.95] student holds the talk key and says: "submit"
[  10.30] student holds the talk key and says: "yes"
[  10.64]   PASS  'submit' then 'yes' finished the session
[  10.64]   PASS  state is Submitted
[  11.47]   PASS  pads still speak after submission
[  12.48] VERIFY  audit log and results.csv
[  12.50]   PASS  exactly one final_answer line in the audit log
[  12.50]   PASS  final_answer has two lines, each with a transcript field and a formatted field
[  12.50]   PASS  the final transcripts are the words that were said
[  12.50]   PASS  the final formatted lines are the exam-format lines
[  12.50]   PASS  re-running the no-additions check on the logged lines passes
[  12.50]   PASS  the logged SHA-256 is the SHA-256 over both transcripts and both formatted lines
[  12.50]   PASS  FORMATTER_VERSION 1.0.0 is logged at session start and with the final answer
[  12.50]   PASS  every answer line written (3: two dictated, one changed) logs transcript and formatted
[  12.50]   PASS  each line records why it was written
[  12.50]   PASS  no line needed the transcript fallback
[  12.50]   PASS  the answer to 'is that right?' is logged
[  12.50]   PASS  both submit confirmations are logged: no, then yes
[  12.50]   PASS  commands logged in order: ['read_question', 'list_parts', 'start_answer', 'new_line', 'change_line', 'done', 'submit', 'submit']
[  12.50]   PASS  every hold of the talk key is logged (16)
[  12.50]   PASS  the empty talk and the unknown phrase are logged as such
[  12.50]   PASS  the pad touched during a talk is logged as queued
[  12.50]   PASS  labels spoken: [5, 9, 6, 2, 4]
[  12.50]   PASS  states visited in the expected order
[  12.50]   PASS  every touch and release is in the log (9 touches, 9 releases)
[  12.50]   PASS  audit sequence numbers have no gaps
[  12.50]   PASS  results.csv has a row for this session
[  12.50]   PASS  results.csv: 4 labels heard before submit, 1 edit
[  12.50]   PASS  results.csv carries the same SHA-256
[  12.50]   PASS  results.csv carries the formatted answer, the transcript and the formatter version

----- results.csv (last row) -----
session_id           '20261220-204242-ac0e'
submitted_at_utc     '2026-12-20T15:12:53.571+00:00'
plate                'sample_plate.json'
time_to_submit_s     '10.625'
labels_heard         '4'
edits                '1'
answer_sha256        '9b9172c64e65a6efe923dcce2634d19302eb29e6b7ddd0de97191fc5f3a42f07'
formatter_version    '1.0.0'
answer_formatted     'R₂ and R₃ are in parallel so (R₂ × R₃) / (R₂ + R₃) is 2 Ω.\nSo I submit that the total is 4 Ω + 2 Ω = 6 Ω.'
answer_transcript    'R two and R three are in parallel so R two times R three all over R two plus R three is two ohms\nso I submit that the total is four ohms plus two ohms equals six ohms'

----- audit log: C:\dev\Kolam\dryrun_output\sessions\20261220-204242-ac0e\audit.jsonl (138 lines), touch/release lines left out below -----
   1    0.000  session_start        {"plate_title": "SAMPLE plate for tests and dry runs (not a real exam plate)", "input_source": "scripted-simulator", "stt_model": "none (text injected)", "tts_voice": "en_US-lessac-medium", "formatter_version": "1.0.0", "time_limit_s": 600}
   2    0.000  state                {"from": null, "to": "Question"}
   3    0.000  speak                {"speech": "question", "text": "Question. This is a sample circuit. A battery, a switch and two lamps are connected. Are the two lamps connected in series or in parallel, and what happens to lamp two if lamp one is removed? Explore the diagram with your han...
   4    0.062  talk_start           {"state": "Question"}
   5    0.078  speech_end           {"tag": "question#1", "completed": false}
   6    0.078  state                {"from": "Question", "to": "Exploring"}
   7    0.390  talk_end             {"state": "Exploring"}
   8    0.390  utterance            {"text": "read the question", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Exploring"}
   9    0.390  command              {"name": "read_question", "arg": null, "text": "read the question", "state": "Exploring", "source": "voice"}
  10    0.390  speak                {"speech": "question", "text": "Question. This is a sample circuit. A battery, a switch and two lamps are connected. Are the two lamps connected in series or in parallel, and what happens to lamp two if lamp one is removed?", "tag": "question#2"}
  11    0.406  talk_start           {"state": "Exploring"}
  12    0.406  speech_end           {"tag": "question#2", "completed": false}
  13    0.734  talk_end             {"state": "Exploring"}
  14    0.734  utterance            {"text": "list the parts", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Exploring"}
  15    0.734  command              {"name": "list_parts", "arg": null, "text": "list the parts", "state": "Exploring", "source": "voice"}
  16    0.734  speak                {"speech": "prompt", "text": "Top left: Switch, shown closed. Top middle: Wire along the top, from the switch. Top right: Junction A, where the wire splits into two branches. Middle left: Battery, positive terminal. Centre: Lamp one, on the first branch. Mi...
  20    0.969  gesture              {"gesture": "double_tap", "pad": 5}
  21    0.969  speak                {"speech": "label", "text": "Lamp one, on the first branch", "tag": "label#4", "pad": 5}
  22    0.969  speech_end           {"tag": "parts#3", "completed": false}
  25    2.765  gesture              {"gesture": "hold", "pad": 9}
  26    2.781  speak                {"speech": "label", "text": "Junction A, where the wire splits into two branches", "tag": "label#5", "pad": 9}
  27    2.828  speech_end           {"tag": "label#4", "completed": false}
  29    3.672  talk_start           {"state": "Exploring"}
  32    3.906  speech_end           {"tag": "label#5", "completed": false}
  34    3.922  gesture              {"gesture": "double_tap", "pad": 6}
  35    3.922  label_queued         {"pad": 6, "text": "Lamp two, on the second branch"}
  37    4.937  talk_end             {"state": "Exploring"}
  38    4.937  utterance            {"text": "start answer", "seconds": 1.26, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Exploring"}
  39    4.937  command              {"name": "start_answer", "arg": null, "text": "start answer", "state": "Exploring", "source": "voice"}
  40    4.937  state                {"from": "Exploring", "to": "Answering"}
  41    4.937  speak                {"speech": "prompt", "text": "Answer started. Hold the talk key and say your answer, one step at a time. Say new line for the next step, and done when you finish.", "tag": "answer#7"}
  42    4.937  speak                {"speech": "label", "text": "Lamp two, on the second branch", "tag": "label#6", "pad": 6}
  43    4.953  talk_start           {"state": "Answering"}
  44    4.953  speech_end           {"tag": "label#6", "completed": false}
  45    5.297  talk_end             {"state": "Answering"}
  46    5.297  utterance            {"text": "R two and R three are in parallel so R two into R three divided by R two plus R three is three ohms", "seconds": 0.34, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  47    5.297  answer_line          {"line": 1, "cause": "dictation", "heard": "R two and R three are in parallel so R two into R three divided by R two plus R three is three ohms", "transcript": "R two and R three are in parallel so R two into R three divided by R two plus R three is three o...
  48    5.297  speak                {"speech": "readback", "text": "Line 1. I wrote: R 2 and R 3 are in parallel so R 2 times R 3, all over, R 2 plus R 3 is 3 ohms. Is that right? Say yes, or say the line again.", "tag": "readback#8"}
  49    5.312  talk_start           {"state": "Answering"}
  50    5.312  speech_end           {"tag": "readback#8", "completed": false}
  51    5.640  talk_end             {"state": "Answering"}
  52    5.640  utterance            {"text": "yes", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  53    5.656  ambiguity_answer     {"line": 1, "answer": "yes", "confirmed": true, "formatted": "R₂ and R₃ are in parallel so (R₂ × R₃) / (R₂ + R₃) is 3 Ω."}
  54    5.656  speak                {"speech": "prompt", "text": "Line 1 kept.", "tag": "kept#9"}
  55    5.672  talk_start           {"state": "Answering"}
  56    5.672  speech_end           {"tag": "kept#9", "completed": false}
  57    5.984  talk_end             {"state": "Answering"}
  58    5.984  utterance            {"text": "new line", "seconds": 0.31, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  59    5.984  command              {"name": "new_line", "arg": null, "text": "new line", "state": "Answering", "source": "voice"}
  60    5.984  speak                {"speech": "prompt", "text": "New line.", "tag": "new_line#10"}
  61    6.000  talk_start           {"state": "Answering"}
  62    6.015  speech_end           {"tag": "new_line#10", "completed": false}
  63    6.328  talk_end             {"state": "Answering"}
  64    6.328  utterance            {"text": "so I submit that the total is four ohms plus two ohms equals six ohms", "seconds": 0.31, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  65    6.328  answer_line          {"line": 2, "cause": "dictation", "heard": "so I submit that the total is four ohms plus two ohms equals six ohms", "transcript": "so I submit that the total is four ohms plus two ohms equals six ohms", "formatted": "So I submit that the total is 4 Ω + 2 Ω ...
  66    6.328  speak                {"speech": "readback", "text": "Line 2: so I submit that the total is 4 ohms plus 2 ohms equals 6 ohms.", "tag": "readback#11"}
  70    6.578  gesture              {"gesture": "double_tap", "pad": 2}
  71    6.578  speak                {"speech": "label", "text": "Wire along the bottom, returning to the battery", "tag": "label#12", "pad": 2}
  73    7.437  speech_end           {"tag": "readback#11", "completed": false}
  74    7.469  talk_start           {"state": "Answering"}
  75    7.797  talk_end             {"state": "Answering"}
  76    7.797  utterance            {"text": "", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  77    7.812  nothing_heard        {"state": "Answering"}
  78    7.828  talk_start           {"state": "Answering"}
  79    8.172  talk_end             {"state": "Answering"}
  80    8.187  utterance            {"text": "change line one", "seconds": 0.36, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  81    8.187  command              {"name": "change_line", "arg": 1, "text": "change line one", "state": "Answering", "source": "voice"}
  82    8.187  speak                {"speech": "prompt", "text": "Say the new line 1.", "tag": "change#13"}
  83    8.187  talk_start           {"state": "Answering"}
  84    8.203  speech_end           {"tag": "change#13", "completed": false}
  85    8.265  speech_end           {"tag": "label#12", "completed": false}
  86    8.531  talk_end             {"state": "Answering"}
  87    8.531  utterance            {"text": "R two and R three are in parallel so R two times R three all over R two plus R three is two ohms", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  88    8.531  line_replaced        {"line": 1, "old_transcript": "R two and R three are in parallel so R two into R three divided by R two plus R three is three ohms", "old_formatted": "R₂ and R₃ are in parallel so (R₂ × R₃) / (R₂ + R₃) is 3 Ω.", "edits": 1}
  89    8.531  answer_line          {"line": 1, "cause": "change", "heard": "R two and R three are in parallel so R two times R three all over R two plus R three is two ohms", "transcript": "R two and R three are in parallel so R two times R three all over R two plus R three is two ohms", "fo...
  90    8.531  speak                {"speech": "readback", "text": "Line 1: R 2 and R 3 are in parallel so R 2 times R 3, all over, R 2 plus R 3 is 2 ohms.", "tag": "readback#14"}
  91    8.562  talk_start           {"state": "Answering"}
  92    8.562  speech_end           {"tag": "readback#14", "completed": false}
  93    8.890  talk_end             {"state": "Answering"}
  94    8.890  utterance            {"text": "done", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Answering"}
  95    8.890  command              {"name": "done", "arg": null, "text": "done", "state": "Answering", "source": "voice"}
  96    8.890  state                {"from": "Answering", "to": "Review"}
  97    8.890  speak                {"speech": "readback", "text": "Your answer has 2 lines. Line 1: R 2 and R 3 are in parallel so R 2 times R 3, all over, R 2 plus R 3 is 2 ohms. Line 2: so I submit that the total is 4 ohms plus 2 ohms equals 6 ohms. Say submit, or say change line and its n...
  98    8.906  talk_start           {"state": "Review"}
  99    8.906  speech_end           {"tag": "readback#15", "completed": false}
 100    9.250  talk_end             {"state": "Review"}
 101    9.250  utterance            {"text": "submit", "seconds": 0.34, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Review"}
 102    9.250  command              {"name": "submit", "arg": null, "text": "submit", "state": "Review", "source": "voice"}
 103    9.250  speak                {"speech": "prompt", "text": "Submit your answer? Say yes to submit, or no to keep working.", "tag": "confirm#16"}
 104    9.265  talk_start           {"state": "Review"}
 105    9.265  speech_end           {"tag": "confirm#16", "completed": false}
 106    9.594  talk_end             {"state": "Review"}
 107    9.594  utterance            {"text": "no", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Review"}
 108    9.594  confirm              {"command": "submit", "arg": null, "answer": "no", "confirmed": false, "source": "voice"}
 109    9.594  speak                {"speech": "prompt", "text": "Cancelled. Nothing was changed.", "tag": "cancelled#17"}
 110    9.609  talk_start           {"state": "Review"}
 111    9.609  speech_end           {"tag": "cancelled#17", "completed": false}
 112    9.937  talk_end             {"state": "Review"}
 113    9.937  utterance            {"text": "what do I do now", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Review"}
 114    9.937  not_understood       {"text": "what do I do now", "state": "Review"}
 115    9.937  speak                {"speech": "prompt", "text": "Sorry, I didn't catch that. Say help to hear what you can say.", "tag": "unknown#18"}
 116    9.953  talk_start           {"state": "Review"}
 117    9.953  speech_end           {"tag": "unknown#18", "completed": false}
 118   10.281  talk_end             {"state": "Review"}
 119   10.281  utterance            {"text": "submit", "seconds": 0.33, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Review"}
 120   10.281  command              {"name": "submit", "arg": null, "text": "submit", "state": "Review", "source": "voice"}
 121   10.281  speak                {"speech": "prompt", "text": "Submit your answer? Say yes to submit, or no to keep working.", "tag": "confirm#19"}
 122   10.297  talk_start           {"state": "Review"}
 123   10.312  speech_end           {"tag": "confirm#19", "completed": false}
 124   10.625  talk_end             {"state": "Review"}
 125   10.625  utterance            {"text": "yes", "seconds": 0.31, "stt_latency_s": 0.0, "skipped": "", "wav": null, "state": "Review"}
 126   10.625  confirm              {"command": "submit", "arg": null, "answer": "yes", "confirmed": true, "source": "voice"}
 127   10.625  state                {"from": "Review", "to": "Submitted"}
 128   10.625  final_answer         {"lines": [{"transcript": "R two and R three are in parallel so R two times R three all over R two plus R three is two ohms", "formatted": "R₂ and R₃ are in parallel so (R₂ × R₃) / (R₂ + R₃) is 2 Ω."}, {"transcript": "so I submit that the total is four ohms...
 129   10.625  result_written       {"file": "C:\\dev\\Kolam\\dryrun_output\\results.csv", "session_id": "20261220-204242-ac0e", "submitted_at_utc": "2026-12-20T15:12:53.571+00:00", "plate": "sample_plate.json", "time_to_submit_s": 10.625, "labels_heard": 4, "edits": 1, "answer_sha256": "9b91...
 130   10.625  speak                {"speech": "prompt", "text": "Your answer has been submitted. Thank you.", "tag": "submitted#20"}
 134   11.375  gesture              {"gesture": "double_tap", "pad": 4}
 135   11.375  speak                {"speech": "label", "text": "Battery, positive terminal", "tag": "label#21", "pad": 4}
 136   11.406  speech_end           {"tag": "submitted#20", "completed": false}
 138   12.469  session_end          {"reason": "app closed", "state": "Submitted"}

52 of 52 checks passed.
```

</details>

## ⚠️ Known limits

- **One real board so far.** One ESP32-S3 on its own touch pins, one plate, thresholds tuned once with thin margins (see the status table). The MPR121 builds have never run on hardware. With a new board or plate, the first hour should go to wiring, `tune.py --guided`, and `tune.py --verify` to check that each pad reports its own number.
- **One human voice so far.** The full flow has run with one person speaking (a sighted tester wearing a blindfold), on one plate. No blind users have tried it yet. Speech recognition accuracy was only measured on synthetic speech, which is cleaner than a person at a laptop microphone; accents, quiet speech and room noise will cost accuracy. Run `check_audio.py` and one full practice session with each new speaker.
- **Whisper is not a perfect verbatim recorder.** It tends to drop "um", stutters and false starts, and it chooses the punctuation. The transcript is stored exactly as Whisper gave it, but Whisper itself can smooth speech.
- **The first 0.2 s after the talk key goes down is not recorded,** so that the "microphone on" tone is not in the recording. A student who speaks before the tone ends loses the start of the first word. Wait for the tone. (`TALK_SKIP_S` in config.py.)
- **The formatter depends on how Whisper spells things.** It was built against the spellings seen so far ("R two", "R-two", "R1"). Lower-case single letters ("a plus b") are not treated as symbols, and a capital "A" or "I" counts as a symbol only next to an operator. Anything it does not recognise is left as words, which is safe but less tidy.
- **"new line" and "next step" inside dictation always split the line,** even in a sentence such as "the next step is to add R one".
- **The ambiguity question is asked once,** straight after the line is dictated. If the student goes on without answering, the line stays as written and the final answer records that it was not confirmed.
- **The no-additions check compares content tokens, not meaning.** It guarantees the formatted line has the same words, numbers and operators in the same order as the transcript. Brackets are layout, so it cannot tell a right grouping from a wrong one; that is what the ambiguity question is for.
- **Commands are whole utterances of six words or fewer.** "Change line two" must be said on its own, in one talk.
- **Loudspeakers:** the microphone is only open while the talk key is held and speech stops when it goes down, so the station does not hear itself.
- **A hand laid down slowly, one finger at a time, speaks the last pad it lands on,** because that pad was then held alone for 0.7 s. So does a single finger that simply rests on one pad. This follows the gesture rule as specified.
- **Double tap is strict.** If another pad changes between the two taps, it does not count. Crosstalk between pads will therefore break double taps; fix it in the thresholds. Hold is more forgiving: it restarts its 0.7 s after a neighbour blips.
- **Keyboard simulator:** many keyboards cannot report certain three-key combinations, so resting-hand tests with keys can miss a key.
- **The audit log is append-only by design, not tamper-proof.** Nothing signs it. The SHA-256 proves the final answer text was not altered only if the hash is also kept somewhere else (results.csv, or read out on camera).
- **One plate, one question, no grading.** The answer key is loaded and ignored.
- **Start-up takes a few seconds** while the models load and the labels are prepared.
- **Windows only** as written (sound devices, DPI handling, run.bat).

## 🗂️ Layout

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
docs\                   the two animated pictures in this page
tests\                  unit tests and the sample plate
```
