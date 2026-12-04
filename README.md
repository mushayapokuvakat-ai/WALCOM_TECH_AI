# WALCOM — Voice Control for Your Whole PC

**WALCOM** is a clean-room Windows desktop voice assistant built from scratch for hands-free control of your entire computer, hybrid Cloud + Offline operation, honest action verification, and commercial readiness.

## Capabilities (Phases 1–4)
- **Hybrid Cloud + Offline Brain (`HybridEngine`)**:
  - **Cloud primary**: Gemini Live (`google-genai`) real-time voice + tool calling with model-ladder failover and session resumption.
  - **Automatic Offline Failover (16 GB RAM CPU-Tuned)**: Switches automatically to local `faster-whisper` (`base` int8) + instant `local_reflex` / `Ollama` (`qwen2.5:3b` with 18-tool smart budget) + neural `piper-tts` / Windows SAPI when internet drops, and reconnects when restored.
  - **Local `"Hey WALCOM"` Wake Word**: Auto-sleeps after 2 minutes of silence; zero cloud audio while asleep; supports one-breath wake + command.
- **Everyday Companion (`🧠` Hub on HUD)**:
  - **DPAPI-Encrypted Memory (`memory.sqlite3`)**: `remember_fact`, `recall_memories`, `forget_memory` + one-click view/delete UI for POPIA/GDPR transparency.
  - **Routines, Smart Reminders & Quiet Hours**: `set_reminder`, `create_routine` (`daily`, `weekly`, `interval`), customizable **Morning Briefing**, and `set_quiet_hours` (holds back unprompted routines while explicit reminders still ring).
  - **SSRF-Safe Background Deep Research**: `start_deep_research`, `get_research_status`, `cancel_research_task` — isolated from user memory/tools, blocks loopback/private/metadata SSRF on every redirect, verifies exact quotes in Python code against saved pages, sanitizes citations, and writes cited Markdown reports.
  - **Weather, Encrypted Agenda, Email & WhatsApp**: `get_weather` (Open-Meteo, auto-infers home city from memory), `add_calendar_event` / `list_upcoming_events` (encrypted local SQLite + Google Calendar / `.ics` sync), `compose_email`, `read_outlook_inbox`, `open_whatsapp_chat`, and confirmation-gated `send_whatsapp_message`.
- **Full Hands-Free PC Control**:
  - **UI Automation ("Click by Name")**: `click_element`, `set_element_text`, `inspect_window_elements`, and `mouse_action`.
  - **Voice Mouse Grid (`#`)**: Click-through numbered `1–36` overlay with sub-cell zoom.
  - **Dictation Mode (`✍`)**: Continuous speech-to-text into any app with spoken editing commands and inline punctuation.
  - **Screen Vision, Files + Reversible Undo & Windows Settings**: `describe_screen`, full file/folder ops with `undo_last_action`, Dark/Light theme toggle, Wi-Fi/Bluetooth radios, 22 Settings deep-links, clipboard, and DPAPI secret storage.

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
