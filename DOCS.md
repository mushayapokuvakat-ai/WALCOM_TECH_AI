# WALCOM (`v0.5.0`) — System Architecture, Setup & Remote Control Guide

## 1. Architecture Overview
WALCOM is a clean-room Windows desktop voice assistant built on permissive commercial-friendly licences (`Apache-2.0`, `MIT`, `BSD`, `PSF`, `LGPL-3.0`):
- **`walcom/engine/`**: `HybridEngine` orchestrating `LiveEngine` (Gemini Live cloud audio + tool calling) and `OfflineEngine` (CPU `faster-whisper` + `local_reflex` / `Ollama` + neural `piper-tts` / Windows SAPI), plus local `"Hey WALCOM"` wake-word standby.
- **`walcom/safety.py` & `walcom/undo.py`**: Central `Gate` enforcing `SAFE` / `SENSITIVE` / `CRITICAL` risk levels, user-only confirmations (spoken or clicked), `audit.jsonl` logging, and reversible file/registry undo.
- **`walcom/tools/`**: 74 verified tools covering apps, windows, `IUIAutomation` click-by-name, `1–36` mouse grid, continuous dictation, screen vision, files, media, Windows settings, DPAPI-encrypted memory, routines/reminders, weather, encrypted agenda, email/WhatsApp, and SSRF-safe deep research with code-checked quotes.
- **`walcom/remote.py`**: Authenticated LAN Phone Companion Remote with QR-code and 6-digit PIN pairing.
- **`walcom/plugins.py`**: Single-file drop-in plugin loader (`@plugin_tool`).
- **`packaging/`**: `PyInstaller` (`walcom.spec`) + `Inno Setup 6` (`installer.iss`) + `build_release.py` one-command release builder.

---

## 2. How the Phone Companion Remote (`📱`) Works
1. Clicking **`📱`** on the HUD starts `PhoneDashboardServer` on your PC's local Wi-Fi IP (default port `8765`, zero third-party cloud relay).
2. WALCOM generates a random cryptographic pairing token, a 6-digit PIN, and a session secret.
3. Scanning the QR code on your phone (connected to the same Wi-Fi) visits `http://<pc-lan-ip>:8765/?pair=<token>`.
4. The server verifies the token using `hmac.compare_digest`, sets an `HttpOnly; SameSite=Strict` session cookie (`walcom_sess`), and redirects to `/`. (Manual PIN entry is also supported and locks out brute-force attempts after 5 wrong tries.)
5. From the mobile web UI, you can type or use your phone's mic to send commands, tap quick media/volume/undo buttons, read the live verified action feed, and confirm or cancel pending safety prompts remotely.

---

## 3. Setting Up WALCOM on a New Windows 10/11 Machine

### Option A — End-User Standalone App / Installer (No Python Required)
1. On your build machine, run:
   ```powershell
   .\.venv\Scripts\python.exe packaging\build_release.py
   ```
2. Copy `dist\WALCOM-Setup-0.5.0.exe` (if Inno Setup 6 is installed) or the `dist\WALCOM\` folder to the target PC and launch `WALCOM.exe`.
3. Follow the 3-step Welcome Wizard (Name/City, Gemini API key, and Live Microphone Test).

### Option B — Developer Setup from Git
```powershell
git clone <your-repo-url> walcom
cd walcom
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run.bat
```

---

## 4. Do You Need Ollama?
- **Not required for daily online use** (Gemini Live handles everything) **or basic offline commands** (WALCOM's built-in `faster-whisper` + `local_reflex` + Windows SAPI/Piper executes ~30+ direct PC commands offline without Ollama).
- **Recommended when** you want full offline conversational Q&A, multi-step offline tool chaining, or strict air-gapped **"Offline Only"** operation:
  ```powershell
  winget install Ollama.Ollama
  ollama pull qwen2.5:3b
  ```
