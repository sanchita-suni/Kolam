"""All tunable settings in one place."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent      # the Kolam folder
DEFAULT_PLATE = ROOT / "plates" / "kolam_plate1_circuit.json"
MODELS_DIR = ROOT / "models"
SESSIONS_DIR = ROOT / "sessions"
RESULTS_CSV = ROOT / "results.csv"

# ---- gestures (seconds) -------------------------------------------------
HOLD_S = 0.7            # hold a pad this long to hear its label
REST_S = 3.0            # a pad down this long is a resting hand and is ignored
TAP_MAX_S = 0.35        # longest touch that still counts as a tap
DOUBLE_GAP_S = 0.40     # longest pause between the two taps of a double tap
GROUP_S = 0.30          # pads that land this close together are a hand arriving, not a gesture

# ---- speech to text -----------------------------------------------------
# Chosen by measured latency on this laptop; see README ("Speech to text").
STT_MODEL = "large-v3-turbo"
STT_COMPUTE_TYPE = "float16"
STT_FALLBACK_CPU_MODEL = "small.en"     # used only if the GPU cannot be used
STT_BEAM_SIZE = 5
STT_SPELL_NUMBERS = True                # write numbers as the words spoken, never as digits

# ---- text to speech -----------------------------------------------------
TTS_VOICE = "en_US-lessac-medium"       # Piper voice; see README ("Text to speech")
TTS_LENGTH_SCALE = 1.0                  # >1 = slower speech
TTS_VOLUME = 0.8

# ---- microphone ---------------------------------------------------------
MIC_RATE = 16000
MIC_BLOCK = 480                         # 30 ms
MIC_DEVICE = None                       # None = Windows default input
SPEAKER_DEVICE = None                   # None = Windows default output
MUTE_TAIL_S = 0.45                      # keep ignoring the mic this long after the station speaks

VAD_MIN_RMS = 0.006                     # never treat anything quieter than this as speech
VAD_FLOOR_RATIO = 3.0                   # speech = this many times louder than the room

COMMAND_END_SILENCE_S = 0.55            # a command ends after this much silence
COMMAND_MIN_S = 0.25
COMMAND_MAX_S = 6.0

ANSWER_END_SILENCE_S = 3.0              # an answer ends after this much silence (or Space)
ANSWER_NO_SPEECH_S = 12.0               # give up if nothing is said at all
ANSWER_MAX_S = 120.0
PARTIAL_EVERY_S = 2.5                   # live transcript refresh while recording
