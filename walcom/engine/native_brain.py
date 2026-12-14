"""Embedded Native WALCOM-Core C++ GGUF Runtime (llama.cpp) & Option-A Auto-Downloader.

Eliminates any dependency on Gemini API keys OR external Ollama installations:
  1. Auto-downloads the MIT-licensed Windows x64 CPU `llama-server.exe` runtime (~25 MB)
     into `%APPDATA%\\WALCOM\\bin\\llama\\` on first use.
  2. Auto-downloads the `WALCOM-Core` quantized `.gguf` brain (~1.9 GB, Option A) into
     `%APPDATA%\\WALCOM\\models\\walcom_core\\` — OR loads any custom fine-tuned `.gguf`
     imported from disk/USB or hosted on your Hugging Face repository.
  3. Supervises `llama-server.exe` as a silent background child process (`CREATE_NO_WINDOW`)
     tuned for 16 GB RAM CPU-only Windows laptops, exposing an OpenAI-compatible tool-calling
     endpoint on `http://127.0.0.1:<port>/v1`.
"""
from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable

import httpx

from .. import paths

log = logging.getLogger("walcom.native_brain")

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# Official fine-tuned WALCOM-Core 3B GGUF hosted on Hugging Face (Option-A customer auto-download)
DEFAULT_CORE_GGUF_URL = (
    "https://huggingface.co/engten/walcom-core-3b-gguf/resolve/main/walcom-core-3b-q4_k_m.gguf"
)
DEFAULT_CORE_FILENAME = "walcom-core-3b-q4_k_m.gguf"

LLAMA_CPP_RELEASES_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8"


def _select_win_cpu_x64_asset(releases_payload: object) -> tuple[str, str]:
    """Find the best Windows x64 CPU zip asset across recent llama.cpp releases.

    Handles both modern naming (`llama-bXXXX-bin-win-x64.zip`) and legacy naming
    (`llama-bXXXX-bin-win-cpu-x64.zip`), and skips brand-new tags whose CI builds
    haven't finished uploading Windows artifacts yet.
    """
    gpu_or_other_arch = ("cuda", "cudart", "vulkan", "sycl", "hip", "rocm", "opencl", "kompute", "arm64", "clblast")
    releases = releases_payload if isinstance(releases_payload, list) else [releases_payload]
    for rel in releases:
        if not isinstance(rel, dict):
            continue
        assets = rel.get("assets") or []
        # Pass 1: exact canonical names (`-bin-win-x64.zip` or `-bin-win-cpu-x64.zip`)
        for a in assets:
            raw_name = str(a.get("name") or "")
            nm = raw_name.lower()
            url = str(a.get("browser_download_url") or "")
            if url and (nm.endswith("-bin-win-x64.zip") or nm.endswith("-bin-win-cpu-x64.zip")):
                return url, raw_name
        # Pass 2: any Windows x64 CPU zip (e.g. avx2 / noavx) excluding GPU & ARM64 builds
        for a in assets:
            raw_name = str(a.get("name") or "")
            nm = raw_name.lower()
            url = str(a.get("browser_download_url") or "")
            if (
                url
                and nm.endswith(".zip")
                and "win" in nm
                and "x64" in nm
                and not any(bad in nm for bad in gpu_or_other_arch)
            ):
                return url, raw_name
    return "", ""


def native_models_dir() -> Path:
    d = paths.data_dir() / "models" / "walcom_core"
    d.mkdir(parents=True, exist_ok=True)
    return d


def llama_bin_dir() -> Path:
    d = paths.data_dir() / "bin" / "llama"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_llama_server_exe() -> Path | None:
    on_path = shutil.which("llama-server")
    if on_path:
        return Path(on_path)
    d = llama_bin_dir()
    direct = d / "llama-server.exe"
    if direct.exists():
        return direct
    for sub in d.rglob("llama-server.exe"):
        return sub
    return None


def resolve_active_gguf_path(custom_path: str = "") -> Path | None:
    if custom_path.strip():
        p = Path(custom_path.strip())
        if p.exists() and p.is_file() and p.stat().st_size > 10_000_000:
            return p
    d = native_models_dir()
    preferred = d / DEFAULT_CORE_FILENAME
    if preferred.exists() and preferred.stat().st_size > 10_000_000:
        return preferred
    ggufs = sorted(d.glob("*.gguf"), key=lambda x: x.stat().st_mtime, reverse=True)
    for g in ggufs:
        if g.stat().st_size > 10_000_000:
            return g
    return None


def import_local_gguf(source_file: str | Path) -> Path:
    """Import a fine-tuned .gguf file from Downloads / USB into WALCOM's model store."""
    src = Path(source_file)
    if not src.exists() or src.suffix.lower() != ".gguf":
        raise ValueError("Please select a valid .gguf model file.")
    dest = native_models_dir() / src.name
    if src.resolve() != dest.resolve():
        shutil.copy2(str(src), str(dest))
    return dest


def _stream_download(
    url: str,
    dest: Path,
    label: str,
    on_progress: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    existing = tmp.stat().st_size if tmp.exists() else 0
    headers = {"Range": f"bytes={existing}-"} if existing > 0 else {}

    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        with client.stream("GET", url, headers=headers) as r:
            if r.status_code == 416:  # range already complete
                tmp.replace(dest)
                return dest
            if existing > 0 and r.status_code != 206:
                existing = 0
            r.raise_for_status()
            total = int(r.headers.get("Content-Length") or 0) + existing
            done_bytes = existing
            mode = "ab" if existing > 0 else "wb"
            last_emit = 0.0
            with open(tmp, mode) as f:
                for chunk in r.iter_bytes(chunk_size=262144):
                    if cancel_event and cancel_event.is_set():
                        raise RuntimeError("Download cancelled.")
                    if not chunk:
                        continue
                    f.write(chunk)
                    done_bytes += len(chunk)
                    now = time.monotonic()
                    if on_progress and (now - last_emit) >= 0.35:
                        last_emit = now
                        mb_done = done_bytes / (1024 * 1024)
                        if total > 0:
                            mb_tot = total / (1024 * 1024)
                            pct = min(100, int((done_bytes * 100) / total))
                            on_progress(f"DOWNLOADING {label}: {mb_done:.0f}/{mb_tot:.0f} MB ({pct}%)")
                        else:
                            on_progress(f"DOWNLOADING {label}: {mb_done:.0f} MB")
    tmp.replace(dest)
    return dest


def ensure_llama_server_binary(
    on_progress: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Ensure Windows x64 CPU llama-server.exe is present, downloading from llama.cpp releases if needed."""
    existing = find_llama_server_exe()
    if existing is not None:
        return existing

    if on_progress:
        on_progress("RESOLVING EMBEDDED C++ LLAMA.CPP ENGINE...")
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        r = client.get(LLAMA_CPP_RELEASES_API, headers={"Accept": "application/vnd.github+json"})
        r.raise_for_status()
        payload = r.json()

    chosen_url, chosen_name = _select_win_cpu_x64_asset(payload)
    if not chosen_url:
        raise RuntimeError("Could not locate Windows x64 CPU asset in recent llama.cpp releases.")

    zip_dest = llama_bin_dir() / chosen_name
    _stream_download(chosen_url, zip_dest, "C++ VOICE BRAIN RUNTIME", on_progress, cancel_event)

    if on_progress:
        on_progress("EXTRACTING C++ RUNTIME...")
    with zipfile.ZipFile(zip_dest, "r") as zf:
        zf.extractall(llama_bin_dir())
    zip_dest.unlink(missing_ok=True)

    exe = find_llama_server_exe()
    if exe is None:
        raise RuntimeError("Extracted llama.cpp archive did not contain llama-server.exe.")
    return exe


def ensure_walcom_core_gguf(
    model_url: str = "",
    custom_path: str = "",
    on_progress: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Return existing GGUF path or auto-download the WALCOM-Core GGUF model (Option A)."""
    existing = resolve_active_gguf_path(custom_path)
    if existing is not None:
        return existing

    url = (model_url or DEFAULT_CORE_GGUF_URL).strip()
    fname = url.rstrip("/").split("/")[-1].split("?")[0]
    if not fname.lower().endswith(".gguf"):
        fname = DEFAULT_CORE_FILENAME
    dest = native_models_dir() / fname
    return _stream_download(url, dest, "WALCOM-CORE MODEL", on_progress, cancel_event)


def _pick_free_port(preferred: int = 11435) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class NativeBrainServer:
    """Manages WALCOM's embedded C++ llama-server process on 127.0.0.1."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._port: int = 11435
        self._loaded_gguf: str = ""

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._port}/v1"

    def ensure_started(
        self,
        model_url: str = "",
        custom_path: str = "",
        on_progress: Callable[[str], None] | None = None,
    ) -> tuple[str, str]:
        """Ensure binary + GGUF exist, start llama-server if needed, and return (base_url, model_name)."""
        exe = ensure_llama_server_binary(on_progress=on_progress)
        gguf = ensure_walcom_core_gguf(
            model_url=model_url, custom_path=custom_path, on_progress=on_progress
        )

        with self._lock:
            if self.is_running and self._loaded_gguf == str(gguf):
                return self.base_url, gguf.stem
            self.stop()
            self._port = _pick_free_port(11435)
            threads = min(6, max(2, (os.cpu_count() or 4) - 2))
            cmd = [
                str(exe),
                "-m",
                str(gguf),
                "--host",
                "127.0.0.1",
                "--port",
                str(self._port),
                "-c",
                "4096",
                "-t",
                str(threads),
                "--jinja",
            ]
            if on_progress:
                on_progress(f"STARTING WALCOM-CORE ({gguf.name})...")
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(exe.parent),
                creationflags=CREATE_NO_WINDOW,
            )
            self._loaded_gguf = str(gguf)

        # Wait up to 35s for C++ model mmap warm-up
        deadline = time.monotonic() + 35.0
        health_url = f"http://127.0.0.1:{self._port}/health"
        with httpx.Client(timeout=2.0, trust_env=False) as client:
            while time.monotonic() < deadline:
                if not self.is_running:
                    raise RuntimeError("Embedded llama-server exited unexpectedly during model load.")
                try:
                    r = client.get(health_url)
                    if r.status_code == 200:
                        return self.base_url, gguf.stem
                except Exception:
                    pass
                time.sleep(0.35)

        raise RuntimeError("Timed out waiting for embedded WALCOM-Core brain to become ready.")

    def stop(self) -> None:
        with self._lock:
            p = self._proc
            self._proc = None
            self._loaded_gguf = ""
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=3.0)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass


NATIVE_BRAIN = NativeBrainServer()
