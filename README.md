# WALCOM — Voice Control for Your Whole PC

**WALCOM** (`v0.5.0`) is a clean-room Windows desktop voice assistant built from scratch for hands-free control of your entire computer, hybrid Cloud + Offline operation, honest action verification, and commercial distribution.

## Capabilities (Phases 1–5)
- **Product-Ready Desktop Experience**:
  - **First-Run Onboarding Wizard**: Interactive 3-step setup with a **live Microphone Test Meter**, engine selector, home-city setup, and voice cheat sheet.
  - **System Tray & Windows Auto-Start**: Runs quietly in the Windows notification area and optionally launches at sign-in (`HKCU\...\Run`).
  - **Authenticated Phone Companion Remote (`📱`)**: Pair any phone on your Wi-Fi via **QR code or 6-digit PIN** (`HttpOnly; SameSite=Strict` session cookies + brute-force PIN lockout) to send commands, tap media/volume/undo controls, and approve safety prompts remotely.
  - **Drop-In Plugin System (`🧩`)**: Drop a single `.py` file into `plugins/` or `%APPDATA%\WALCOM\plugins/` using `@plugin_tool(...)` — fault-isolated per plugin and manageably enabled/disabled in the Companion Hub. Ships with `pomodoro_focus.py`.
  - **Privacy-First Crash Diagnostics & Release Updater**: Off-by-default crash logger that scrubs API keys, Bearer tokens, DPAPI blobs, and Windows usernames, plus semantic GitHub release checks and SHA-256 installer verification.
  - **One-Command Standalone `.exe` & Installer Pipeline**: `packaging/build_release.py` (`PyInstaller` + `Inno Setup 6`).
- **Hybrid Cloud + Offline Brain (`HybridEngine`)**:
  - Gemini Live primary with automatic failover to local CPU `faster-whisper` (`base` int8) + `local_reflex` / `Ollama` (`qwen2.5:3b`) + neural `piper-tts` / Windows SAPI, plus local `"Hey WALCOM"` wake word.
- **Everyday Companion (`🧠`) & Full Hands-Free PC Control**:
  - DPAPI-encrypted Memory, Routines/Reminders & Quiet Hours, SSRF-safe Deep Research with code quote verification, Weather, Encrypted Agenda, Email & WhatsApp, UI Automation (`click_element`), `1–36` Voice Mouse Grid (`#`), Dictation Mode (`✍`), Screen Vision, Files + Undo, and Windows Settings.

## Quick Start (Development)
Double-click `run.bat` or run from PowerShell:
```powershell
cd walcom
.\.venv\Scripts\python.exe main.py
```

## Build Standalone `WALCOM.exe` & Installer
```powershell
cd walcom
.\.venv\Scripts\python.exe packaging\build_release.py
```

## Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest
```
