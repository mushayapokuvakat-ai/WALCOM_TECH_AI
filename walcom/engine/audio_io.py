"""Microphone capture and speaker playback (16-bit mono PCM)."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import numpy as np
import sounddevice as sd

log = logging.getLogger("walcom.audio")

MIC_RATE = 16000        # what Gemini Live expects
SPK_RATE = 24000        # what Gemini Live sends
MIC_BLOCK = 640         # 40 ms


def list_devices(kind: str) -> list[str]:
    """Device names for 'input' or 'output', limited to the default host API (what Windows shows)."""
    try:
        default_api = sd.default.hostapi if isinstance(sd.default.hostapi, int) else 0
        apis = sd.query_hostapis()
        # Prefer the MME host API on Windows: names are short and every entry works.
        mme = next((i for i, a in enumerate(apis) if "MME" in a["name"]), default_api)
        out: list[str] = []
        for d in sd.query_devices():
            if d["hostapi"] != mme:
                continue
            ch = d["max_input_channels"] if kind == "input" else d["max_output_channels"]
            if ch > 0 and d["name"] not in out and "Mapper" not in d["name"]:
                out.append(d["name"])
        return out
    except Exception:
        return []


def _device_index(name: str, kind: str):
    if not name:
        return None
    for i, d in enumerate(sd.query_devices()):
        ch = d["max_input_channels"] if kind == "input" else d["max_output_channels"]
        if ch > 0 and d["name"] == name:
            return i
    return None


class Microphone:
    def __init__(self, on_chunk: Callable[[bytes, float], None], device: str = ""):
        self.on_chunk = on_chunk
        self.device = device
        self._stream: sd.RawInputStream | None = None

    def start(self) -> None:
        self.stop()

        def cb(indata, frames, _time, status):
            buf = bytes(indata)
            samples = np.frombuffer(buf, dtype=np.int16)
            level = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)) / 32768.0) if samples.size else 0.0
            self.on_chunk(buf, level)

        self._stream = sd.RawInputStream(samplerate=MIC_RATE, blocksize=MIC_BLOCK, channels=1,
                                         dtype="int16", callback=cb,
                                         device=_device_index(self.device, "input"))
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None


class Speaker:
    """Streams PCM chunks to the output device from an internal buffer."""

    TAIL = 0.35   # seconds after the buffer empties that we still count as 'speaking' (room echo)

    def __init__(self, device: str = ""):
        self.device = device
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._last_audio = 0.0
        self._stream: sd.RawOutputStream | None = None
        self.level = 0.0

    def start(self) -> None:
        self.stop()

        def cb(outdata, frames, _time, status):
            need = frames * 2
            with self._lock:
                chunk = bytes(self._buf[:need])
                del self._buf[:need]
            if chunk:
                self._last_audio = time.monotonic()
                s = np.frombuffer(chunk, dtype=np.int16)
                self.level = float(np.sqrt(np.mean(s.astype(np.float32) ** 2)) / 32768.0)
            else:
                self.level = 0.0
            if len(chunk) < need:
                chunk += b"\x00" * (need - len(chunk))
            outdata[:] = chunk

        self._stream = sd.RawOutputStream(samplerate=SPK_RATE, blocksize=960, channels=1, dtype="int16",
                                          callback=cb, device=_device_index(self.device, "output"))
        self._stream.start()

    def play(self, pcm: bytes) -> None:
        with self._lock:
            self._buf.extend(pcm)

    def flush(self) -> None:
        with self._lock:
            self._buf.clear()

    def is_active(self) -> bool:
        with self._lock:
            pending = len(self._buf) > 0
        return pending or (time.monotonic() - self._last_audio) < self.TAIL

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
