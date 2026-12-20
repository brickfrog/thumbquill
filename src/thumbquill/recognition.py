from array import array
import os
from pathlib import Path
import sys
import wave

MODEL_NAME = "cohere-transcribe-2.0-Q8_0.gguf"


def default_model() -> Path:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return cache / "voice-compare" / MODEL_NAME


def read_pcm(path: Path) -> array:
    if not path.is_file():
        raise ValueError(f"Expected a regular WAV file at {path}")
    with wave.open(str(path)) as wav:
        if (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) != (1, 16000, 2):
            raise ValueError("Expected a 16 kHz, mono, 16-bit PCM WAV.")
        samples = wav.readframes(wav.getnframes())
    return float_pcm(samples)


def float_pcm(data: bytes | bytearray, byteorder: str = "little") -> array:
    if not data:
        raise ValueError("The WAV file contains no audio.")
    samples = array("h", data)
    if sys.byteorder != byteorder:
        samples.byteswap()
    return array("f", (sample / 32768 for sample in samples))


def transcribe(session, source: Path | bytearray, byteorder: str = "little") -> str:
    pcm = read_pcm(source) if isinstance(source, Path) else float_pcm(source, byteorder)
    result = session.run(pcm, language="en", transcript_style="clean", timestamps="none")
    return result.text.strip()
