"""Local offline speech pipeline: Adaptive VAD + CPU Whisper STT + Piper / SAPI TTS.

Designed for 16 GB RAM CPU-only Windows laptops:
  * faster-whisper ('base', int8) transcribes in ~0.4–0.9 s on CPU with a silent
    warm-up pass at load time so the first spoken command has zero kernel lag.
  * Piper neural TTS synthesizes ~15x faster than real-time on CPU; if a neural
    voice hasn't been downloaded yet, Windows SAPI synthesizes in-memory PCM so
    offline speaking ALWAYS works immediately even with zero internet.
"""
from __future__ import annotations

import collections
import io
import logging
import os
import re
import sys
import threading
import urllib.request
import warnings
import wave
from pathlib import Path
from typing import Callable

import numpy as np

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
warnings.filterwarnings("ignore", message=".*unauthenticated requests to the HF Hub.*")
logging.getLogger("huggingface_hub").setLevel(logging.ERROR)

from .. import paths
from .audio_io import MIC_BLOCK, MIC_RATE, SPK_RATE

log = logging.getLogger("walcom.local_speech")

# Curated Piper voices (HuggingFace rhasspy/piper-voices v1.0.0)
PIPER_VOICES: dict[str, tuple[str, str]] = {
    "en": (
        "en_US-lessac-medium",
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium",
    ),
    "es": (
        "es_ES-davefx-medium",
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/es/es_ES/davefx/medium/es_ES-davefx-medium",
    ),
    "fr": (
        "fr_FR-siwis-medium",
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/fr/fr_FR/siwis/medium/fr_FR-siwis-medium",
    ),
    "de": (
        "de_DE-thorsten-medium",
        "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/de/de_DE/thorsten/medium/de_DE-thorsten-medium",
    ),
}

_WHISPER_HALLUCINATIONS = {
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "thanks for watching!",
    "you",
    "bye.",
    "subtitles by the amara.org community",
}


def whisper_cache_dir() -> Path:
    d = paths.data_dir() / "models" / "whisper"
    d.mkdir(parents=True, exist_ok=True)
    return d


def piper_cache_dir() -> Path:
    d = paths.data_dir() / "models" / "piper"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ═══════════════════════════════════════════════════════════ Adaptive VAD ══
class SpeechSegmenter:
    """Energy-based voice activity segmenter with 320 ms pre-roll buffer."""

    PRE_ROLL_CHUNKS = 8          # 8 * 40 ms = 320 ms before speech onset
    SILENCE_END_CHUNKS = 16      # 16 * 40 ms = 640 ms of silence ends utterance
    MIN_SPEECH_CHUNKS = 5        # >= 200 ms of speech
    MAX_UTTERANCE_CHUNKS = 550   # 22 s cap

    def __init__(self) -> None:
        self._pre: collections.deque[bytes] = collections.deque(maxlen=self.PRE_ROLL_CHUNKS)
        self._active: bytearray = bytearray()
        self._in_speech = False
        self._voiced_chunks = 0
        self._quiet_chunks = 0
        self._total_chunks = 0
        self.noise_floor = 0.004

    def reset(self) -> None:
        self._pre.clear()
        self._active.clear()
        self._in_speech = False
        self._voiced_chunks = 0
        self._quiet_chunks = 0
        self._total_chunks = 0

    def flush(self) -> bytes | None:
        """Force-complete any in-progress utterance (e.g. when Push-to-Talk key releases)."""
        if not self._in_speech or self._voiced_chunks < 3:
            self.reset()
            return None
        out = bytes(self._active)
        self.reset()
        return out

    def feed(self, pcm: bytes, rms: float) -> bytes | None:
        """Feed one 40 ms 16 kHz PCM chunk. Returns complete utterance PCM when speech ends."""
        threshold = max(0.011, min(0.065, self.noise_floor * 3.4))
        is_voice = rms >= threshold

        if not self._in_speech:
            # Adapt noise floor fast downward, very slowly upward
            if rms < self.noise_floor:
                self.noise_floor = self.noise_floor * 0.85 + rms * 0.15
            else:
                self.noise_floor = self.noise_floor * 0.992 + rms * 0.008
            self._pre.append(pcm)
            if is_voice:
                self._in_speech = True
                self._voiced_chunks = 1
                self._quiet_chunks = 0
                self._total_chunks = len(self._pre)
                self._active.clear()
                for prev in self._pre:
                    self._active.extend(prev)
            return None

        # Inside an utterance
        self._active.extend(pcm)
        self._total_chunks += 1
        if is_voice:
            self._voiced_chunks += 1
            self._quiet_chunks = 0
        else:
            self._quiet_chunks += 1

        if self._quiet_chunks >= self.SILENCE_END_CHUNKS or self._total_chunks >= self.MAX_UTTERANCE_CHUNKS:
            utterance = bytes(self._active) if self._voiced_chunks >= self.MIN_SPEECH_CHUNKS else None
            self.reset()
            return utterance
        return None


# ═══════════════════════════════════════════════════════════ Local STT ════
class LocalWhisperSTT:
    """Thread-safe CPU faster-whisper wrapper with warm-up."""

    def __init__(self, model_size: str = "base") -> None:
        self.model_size = model_size or "base"
        self._model = None
        self._lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def ensure_loaded(self, on_progress: Callable[[str], None] | None = None) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            from faster_whisper import WhisperModel

            if on_progress:
                on_progress(f"Loading local Whisper '{self.model_size}' speech model…")
            model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8",
                cpu_threads=4,
                download_root=str(whisper_cache_dir()),
            )
            # Warm-up pass on 0.15s of silence so CTranslate2 kernels initialize upfront
            silence = np.zeros(int(MIC_RATE * 0.15), dtype=np.float32)
            list(model.transcribe(silence, beam_size=1, vad_filter=False)[0])
            self._model = model

    def transcribe_pcm(self, pcm_16k: bytes) -> tuple[str, str]:
        """Return (text, language_code) from 16 kHz int16 mono PCM bytes."""
        if not pcm_16k:
            return "", "en"
        self.ensure_loaded()
        samples = np.frombuffer(pcm_16k, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size < MIC_RATE // 5:
            return "", "en"
        with self._lock:
            segments, info = self._model.transcribe(  # type: ignore[union-attr]
                samples,
                beam_size=1,
                best_of=1,
                vad_filter=True,
                without_timestamps=True,
                condition_on_previous_text=False,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
        if text.lower().strip(" .!?") in _WHISPER_HALLUCINATIONS:
            return "", info.language or "en"
        return text, (info.language or "en")


# ═══════════════════════════════════════════════════════════ Local TTS ════
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|(?<=[。！？؟])")


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(text.strip()) if p and p.strip()]
    return parts or ([text.strip()] if text.strip() else [])


def resample_int16(pcm: bytes, src_rate: int, dst_rate: int = SPK_RATE) -> bytes:
    if not pcm or src_rate == dst_rate:
        return pcm
    arr = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if arr.size == 0:
        return b""
    new_len = max(1, round(arr.size * dst_rate / src_rate))
    x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
    interp = np.interp(x_new, x_old, arr)
    return np.clip(interp, -32768, 32767).astype(np.int16).tobytes()


def download_piper_voice(lang: str = "en") -> Path:
    """Download a Piper .onnx + .onnx.json voice into %APPDATA%\\WALCOM\\models\\piper."""
    name, base_url = PIPER_VOICES.get(lang, PIPER_VOICES["en"])
    dest_dir = piper_cache_dir()
    onnx_path = dest_dir / f"{name}.onnx"
    json_path = dest_dir / f"{name}.onnx.json"
    if not onnx_path.exists() or onnx_path.stat().st_size < 100_000:
        tmp = onnx_path.with_suffix(".onnx.part")
        urllib.request.urlretrieve(f"{base_url}.onnx", str(tmp))  # noqa: S310
        tmp.replace(onnx_path)
    if not json_path.exists() or json_path.stat().st_size < 100:
        tmp_j = json_path.with_suffix(".json.part")
        urllib.request.urlretrieve(f"{base_url}.onnx.json", str(tmp_j))  # noqa: S310
        tmp_j.replace(json_path)
    return onnx_path


def find_cached_piper_voice(lang: str = "en") -> Path | None:
    d = piper_cache_dir()
    if lang in PIPER_VOICES:
        p = d / f"{PIPER_VOICES[lang][0]}.onnx"
        if p.exists() and p.stat().st_size > 100_000:
            return p
    en_p = d / f"{PIPER_VOICES['en'][0]}.onnx"
    if en_p.exists() and en_p.stat().st_size > 100_000:
        return en_p
    any_onnx = sorted(d.glob("*.onnx"))
    return any_onnx[0] if any_onnx else None


class LocalTTS:
    """Synthesizes speech to 24 kHz PCM via neural Piper (if cached) or Windows SAPI."""

    def __init__(self) -> None:
        self._piper_voices: dict[str, object] = {}
        self._lock = threading.Lock()

    def synthesize_stream(
        self,
        text: str,
        lang: str,
        on_pcm_24k: Callable[[bytes], None],
        cancel_event: threading.Event | None = None,
    ) -> None:
        for sentence in split_sentences(text):
            if cancel_event and cancel_event.is_set():
                return
            pcm = self._synth_sentence(sentence, lang)
            if pcm and not (cancel_event and cancel_event.is_set()):
                on_pcm_24k(pcm)

    def _synth_sentence(self, sentence: str, lang: str) -> bytes:
        onnx_path = find_cached_piper_voice(lang)
        if onnx_path is not None:
            try:
                return self._synth_piper(onnx_path, sentence)
            except Exception:
                log.warning("Piper synthesis failed; falling back to Windows SAPI", exc_info=True)
        return self._synth_sapi(sentence)

    def _synth_piper(self, onnx_path: Path, sentence: str) -> bytes:
        try:
            from piper_tts.voice import PiperVoice  # type: ignore[import-not-found]
        except ImportError:
            from piper.voice import PiperVoice

        key = str(onnx_path)
        with self._lock:
            voice = self._piper_voices.get(key)
            if voice is None:
                voice = PiperVoice.load(str(onnx_path))
                self._piper_voices[key] = voice

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            # PiperVoice.synthesize_wav in piper-tts >=1.3 / synthesize in 1.2
            if hasattr(voice, "synthesize_wav"):
                voice.synthesize_wav(sentence, wf)  # type: ignore[attr-defined]
            else:
                voice.synthesize(sentence, wf)  # type: ignore[attr-defined]
        buf.seek(0)
        with wave.open(buf, "rb") as rf:
            rate = rf.getframerate()
            raw = rf.readframes(rf.getnframes())
        return resample_int16(raw, rate, SPK_RATE)

    def _synth_sapi(self, sentence: str) -> bytes:
        if sys.platform != "win32":
            return b""
        try:
            import pythoncom  # type: ignore
            import win32com.client  # type: ignore

            pythoncom.CoInitialize()
            try:
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                stream = win32com.client.Dispatch("SAPI.SpMemoryStream")
                # SAFT22kHz16BitMono = 22
                stream.Format.Type = 22
                voice.AudioOutputStream = stream
                from ..settings import Settings

                voice.Rate = int(Settings.load().speech_rate)
                voice.Speak(sentence)
                raw_variant = stream.GetData()
                pcm_22k = bytes(raw_variant) if raw_variant else b""
                return resample_int16(pcm_22k, 22050, SPK_RATE)
            finally:
                pythoncom.CoUninitialize()
        except Exception:
            log.debug("SAPI memory stream synthesis failed", exc_info=True)
            return b""
