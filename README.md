# WALCOM — Voice Control for Your Whole PC

**WALCOM** is a clean-room Windows desktop voice assistant built from scratch for hands-free control of your entire computer, honest action verification, and commercial readiness.

## Capabilities (Phase 1 + Phase 2)
- **Real-time Voice & Hybrid Text Conversation** powered by Gemini Live (`google-genai`) with automatic model-ladder failover and session resumption.
- **Global Push-to-Talk / Mute Shortcut (`Ctrl+Space`)** that works from inside any application.
- **UI Automation ("Click by Name")**:
  - `click_element`, `set_element_text`, and `inspect_window_elements` read the native Windows `IUIAutomation` accessibility tree to click buttons, links, tabs, menus, checkboxes, and fill inputs by spoken name.
- **Voice Mouse Grid & Direct Mouse**:
  - `show_mouse_grid`, `zoom_mouse_grid`, `click_mouse_grid`, `hide_mouse_grid` overlay a click-through numbered 6×6 grid (cells 1–36) with sub-cell zoom for custom canvases or unlabeled apps, alongside `mouse_action` (click, double-click, right-click, drag, scroll).
- **Hands-Free Dictation Mode (`✍`)**:
  - Continuous speech-to-text typing into any focused app (`set_dictation_mode` or HUD `✍` button) with spoken editing commands (`"new line"`, `"new paragraph"`, `"delete that"`, `"delete word"`, `"select all"`, `"undo"`, `"save file"`, `"stop dictation"`) and inline punctuation.
- **Screen Vision**:
  - `describe_screen` captures the active window or full screen and uses Gemini Vision to read dialogs, summarize pages, explain charts, or locate unlabeled visual controls.
- **File Operations & Reversible Undo Ledger**:
  - `list_files`, `search_files`, `read_text_file`, `write_text_file`, `create_folder`, `move_or_rename_file`, `copy_file`, `delete_file` (recoverable trash), `open_file_or_folder`, `undo_last_action`, and `list_undo_history`.
- **Apps, Windows & System Settings**:
  - `open_app`, `close_app` (polite `WM_CLOSE`), `switch_to_app`, `window_control` (maximize, minimize, snap, multi-monitor).
  - `set_volume`, `change_volume`, `mute`, `set_brightness`, `change_brightness`, `media_control`.
  - `set_windows_theme` (Dark/Light toggle with undo), `get_wireless_status`, `enable_wireless`, `disable_wireless` (Wi-Fi & Bluetooth), `open_windows_setting`, `read_clipboard`, `write_clipboard`.
  - `get_datetime`, `system_status`, `lock_pc`, `sleep_pc`, `shutdown_pc`, `restart_pc`, `sign_out`, `cancel_shutdown`.
- **Safety Gate, Prompt-Injection Boundary & DPAPI Secrets**:
  - Every tool reports `done` (verified), `unverified`, `failed`, or `ask`.
  - Sensitive/Critical actions require **user** confirmation (spoken phrase/code word or HUD click).
  - External content (files, clipboard, screen vision) is wrapped inside `[UNTRUSTED_DATA]` markers.
  - API key encrypted at rest with **Windows DPAPI** (`%APPDATA%\WALCOM\settings.json`), outside git.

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
