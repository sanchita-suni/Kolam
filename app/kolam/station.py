"""Builds a running station from its parts. Shared by run.py and dryrun.py."""
from __future__ import annotations

from . import config, machine as m
from .controller import Controller
from .listener import Listener
from .stt import Transcriber
from .tts import PiperSynth, Speaker

FIXED_PROMPTS = (
    m.EXPLORE_HINT,
    m.REVIEW_OPTIONS,
    "Question.",
    "When you are ready, say answer.",
    "Speak your answer after the beep.",
    "Say the new last sentence after the beep.",
    "Your answer has been submitted. Thank you.",
    f"Sorry, I did not catch that. {m.REVIEW_OPTIONS}",
    "I did not hear an answer. When you are ready, say answer.",
)


def build(plate, mic, make_sink, source_name: str, stt_model=None, voice=None,
          sessions_dir=None, results_csv=None, log=print):
    """make_sink(rate) -> sink. Returns (controller, speaker, transcriber).
    The controller thread is not started yet."""
    log("Loading the voice...")
    synth = PiperSynth(voice)
    speaker = Speaker(synth, make_sink(synth.rate))
    speaker.start()
    log("Loading speech recognition (first start takes a few seconds)...")
    transcriber = Transcriber(stt_model, log=log)
    log(f"Speech recognition: {transcriber.name} on {transcriber.device} ({transcriber.compute_type})")
    log("Preparing pad labels...")
    speaker.warm(list(plate.labels.values()) + [plate.question] + list(FIXED_PROMPTS))

    def listener_factory(post, is_speaking):
        return Listener(mic, transcriber, is_speaking, post)

    controller = Controller(
        plate, speaker, listener_factory, source_name,
        sessions_dir=sessions_dir, results_csv=results_csv,
        info={
            "stt_model": transcriber.name, "stt_device": transcriber.device,
            "stt_compute_type": transcriber.compute_type, "tts_voice": synth.name,
        },
    )
    return controller, speaker, transcriber
