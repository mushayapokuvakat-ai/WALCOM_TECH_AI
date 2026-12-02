# WALCOM — Voice Control for Your Whole PC

**WALCOM** is a clean-room Windows desktop voice assistant built from scratch for hands-free control of your entire computer, honest action verification, and commercial readiness.

## Phase 1 Capabilities (Working Core)
- **Real-time Voice & Hybrid Text Conversation** powered by Gemini Live (`google-genai`) with automatic model-ladder failover and session resumption.
- **Global Push-to-Talk / Mute Shortcut (`Ctrl+Space`)** that works from inside any application without stealing keyboard hooks.
- **Self-Echo Guard & Barge-In**: prevents WALCOM from hearing its own speaker output, with optional headphone barge-in.
- **Verified PC Control Tools**:
  - **Apps**: `open_app`, `close_app` (polite `WM_CLOSE`, never force-kills unsaved work), `switch_to_app`, `list_open_windows`, `list_installed_apps`.
  - **Windows**: `window_control` (maximize, minimize, restore, snap left/right/corners, move across monitors, show desktop, switch window, fullscreen).
  - **Keyboard & Dictation**: `type_text` (full Unicode into the active external window, even if WALCOM was clicked), `press_keys` (shortcuts with repeat counts).
  - **Audio, Display & Media**: `set_volume`, `change_volume`, `mute`, `get_volume`, `set_brightness`, `change_brightness`, `media_control`.
  - **Web & System**: `open_website`, `search_web_in_browser`, `get_datetime`, `system_status`, `lock_pc`, `sleep_pc`, `shutdown_pc`, `restart_pc`, `sign_out`, `cancel_shutdown`.
- **Safety Gate & Audit Trail**:
  - Every tool reports `done` (verified), `unverified`, `failed`, or `ask`.
  - Sensitive (`sleep_pc`) and Critical (`shutdown_pc`, `restart_pc`, `sign_out`) actions require **user** confirmation (spoken code word or HUD button click — the model can never confirm its own risky action).
  - API key encrypted at rest with **Windows DPAPI** (`%APPDATA%\WALCOM\settings.json`), outside git version control.

## Quick Start
Double-click `run.bat` or run from PowerShell:
```powershell
cd walcom
.\.venv\Scripts\python.exe main.py
```

## Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest
```
