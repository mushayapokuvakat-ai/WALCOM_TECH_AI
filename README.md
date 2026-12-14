# WALCOM TECH AI (`v2.0.0`)
### Voice & Gesture Control for Your Entire Windows PC — Online, Offline, Educational & Enterprise-Ready

**WALCOM** (`WALCOM TECH AI™`) is a clean-room, commercial-ready real-time voice and touchless-gesture AI desktop system for Windows 10/11. Designed with a pure **White-on-Black (`#000000` / `#FFFFFF`) 60-FPS Live Gesture Core** (zero visual clutter, zero icons/emojis), WALCOM lets anyone control their entire PC, learn from uploaded study documents in real time, manage opt-in email workflows, author Word & Excel reports, and control their laptop online from anywhere.

---

## What's New in `v2.0.0`

| Feature | What WALCOM `v2.0.0` Does |
|---|---|
| **Self-Owned `WALCOM-Core-3B` Native Brain** | Fine-tuned across 100% of WALCOM's `103` tools (`engten/walcom-core-3b-gguf`) and powered by an embedded C++ `llama.cpp` runtime + `faster-whisper` + `piper-tts` / Windows SAPI — **zero API key required, zero third-party rate limits, and zero Ollama install needed**. |
| **Pure Monochrome 60-FPS Gesture UI** | High-contrast `#000000` / `#FFFFFF` typographic HUD with a procedural 60-FPS `QPainter` waveform/orbital canvas and optional **local CPU webcam hand-gesture control** (`PALM_HOLD` = Mute/Pause, `SWIPE_RIGHT` / `SWIPE_LEFT` = Next/Previous Study Topic or Media Track). |
| **Real-Time Student Document Tutor** | Upload any **`.pdf`, `.docx`, `.pptx`, `.txt`, or `.md`** via **`UPLOAD & TEACH`** (or ask by voice). WALCOM extracts every topic into a structured syllabus, teaches each topic aloud step-by-step, answers live interruptions and questions, generates **Practice Quizzes**, and exports **Word (`.docx`) Revision Notes**. |
| **Strict Opt-In Email Reader & Draft Compiler** | **OFF by default** (`email_access_consent = False`). Only when explicitly enabled in **SETTINGS -> BRIEFING & EMAIL**, WALCOM reads unread emails (IMAP/SMTP for Gmail, Outlook/365, Yahoo, `.co.zw` / `.ac.zw` servers + Classic Outlook Desktop MAPI), compiles replies or forwards, asks you for revisions, and sends **only after your confirmation**. |
| **Direct YouTube Playback & Smart Screen Click** | `play_youtube` resolves direct `watch?v=` stream IDs so songs and lectures start playing immediately (*"Play Jah Prayzah on YouTube"*). `click_on_screen` wakes Chrome/Edge DOM accessibility (`WM_GETOBJECT`) and falls back to **Gemini Vision `0..1000` pixel coordinates** for thumbnails and unlabeled web elements. |
| **Startup & Laptop-Wake Executive Briefing** | Optional startup + Windows lid-open wake (`WM_POWERBROADCAST`) briefing covering **Education, Agriculture, Finance, Technology, and Mining** in **Zimbabwe and beyond**, paired with an unread email digest (when opted in). |
| **Anywhere Online Remote + Word Studio** | Pair over **Local Wi-Fi (QR / 6-digit PIN)**, open an **Encrypted Internet HTTPS Tunnel** (`cloudflared`), or link a private **Telegram Bot** to talk to WALCOM online from anywhere, author **Microsoft Word (`.docx`)** files remotely, and review/edit/send staged email drafts. |
| **Enterprise & Institutional Suite** | **Word (`.docx`) Studio** (`write_word_document` with headings, lists, tables & undo), **Corporate Meeting Minutes Generator** (`create_meeting_minutes`), **Excel (`.xlsx`) & CSV Data Analyst** (`analyze_spreadsheet`), **Company Folder SOP Cited Q&A** (`ask_company_knowledge_base`), and **Guided Learning / School Anti-Cheating Mode**. |

---

## Core Platform Capabilities

- **Hybrid Cloud + Automatic Offline Brain**: Uses **Gemini Live** (`google-genai`) for ~0.4 s real-time voice when online, and automatically fails over to 100% local CPU speech (`faster-whisper` + `local_reflex` / `Ollama` + neural `piper-tts` / Windows SAPI) if Wi-Fi drops.
- **Local `"Hey WALCOM"` Wake Word**: Auto-sleeps after 2 minutes of silence; zero audio leaves the PC while sleeping.
- **UI Automation + Numbered `1–36` Voice Mouse Grid + Continuous Dictation**: Click buttons/links by name (`click_element`), overlay a translucent 6x6 zoomable grid (`show_mouse_grid`), or dictate hands-free into any application (`set_dictation_mode`).
- **Reversible Undo & Human-Confirmed Safety Gate**: Say *"undo that"* (`undo_last_action`) to reverse file, Word document, invoice, or Windows theme changes. Sensitive/critical actions require explicit human confirmation and log to `audit.jsonl`.
- **Windows DPAPI Encryption & `[UNTRUSTED_DATA]` Boundary**: Credentials, personal memory (`memory.sqlite3`), agenda (`agenda.sqlite3`), and CRM (`crm.sqlite3`) are encrypted at rest via Windows DPAPI.
- **4 Experience Packs & 12+ Languages**: Switch between **General**, **Accessibility (WCAG AAA)**, **Elder-Care (with Scam & Phishing Guardian)**, and **Small Business & Enterprise**, with support for English, isiZulu, isiXhosa, Afrikaans, Sesotho, Setswana, Sepedi, Kiswahili, French, Portuguese, Spanish, and Arabic.

---

## Quick Start

### Option A — Customer Windows Installer (No Python or Setup Key Required)
1. Run **`WALCOM-Setup-2.0.0.exe`** (or unzip `WALCOM-Windows-x64-v2.0.0.zip` and run `WALCOM.exe`).
2. Complete the 3-step monochrome welcome check (name, microphone test, startup/briefing preference) and start speaking immediately.

### Option B — Run from Source (Developers)
Requirements: **Windows 10/11 (64-bit)** and **Python 3.11–3.14**.

```powershell
git clone https://github.com/mushayapokuvakat-ai/WALCOM_TECH_AI.git
cd WALCOM_TECH_AI
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run.bat
```

### Optional: Full Conversational Offline LLM (16 GB RAM CPU-Only Friendly)
```powershell
winget install Ollama.Ollama
ollama pull qwen2.5:3b
```

---

## Building `WALCOM-Setup-2.0.0.exe`

```powershell
.\.venv\Scripts\python.exe packaging\build_release.py
```
Runs the full `pytest` suite, generates the monochrome `packaging\walcom.ico`, compiles `dist\WALCOM\WALCOM.exe` via PyInstaller, archives `dist\WALCOM-Windows-x64-v2.0.0.zip` (+ `.sha256`), and builds `dist\WALCOM-Setup-2.0.0.exe` via Inno Setup.

---

## Automated Test Suite

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Project Structure

```text
WALCOM_TECH_AI/
├── main.py                     # Desktop entry point (DPI awareness, crash hooks, onboarding, HUD)
├── run.bat                     # One-click developer launcher
├── requirements.txt            # Commercial-friendly runtime dependencies
├── DOCS.md                     # Architecture, Remote Tunnel, Tutor, Email & Setup guide
├── walcom/
│   ├── engine/                 # HybridEngine, Gemini Live, OfflineEngine, Whisper/Piper, Ollama, Wake Word
│   ├── tools/                  # 98+ verified OS, Browser/YouTube, Tutor, Opt-In Email, Word/Excel/SOP & Vertical tools
│   ├── ui/                     # Pure White-on-Black 60-FPS Gesture HUD, Settings, Hub, Onboarding, Grid, QR/Tunnel
│   ├── tutor.py                # PDF / DOCX / PPTX / TXT syllabus parser & interactive tutor state machine
│   ├── email_client.py         # Strict opt-in IMAP/SMTP + Outlook MAPI client & staged draft state machine
│   ├── briefing.py             # Zimbabwe & Global 5-sector RSS/news + opt-in email executive briefing
│   ├── tunnel.py               # Encrypted Anywhere HTTPS Tunnel (cloudflared) & Private Telegram Bridge
│   ├── gestures.py             # Local CPU OpenCV touchless hand-gesture detector
│   ├── remote.py               # Zero-emoji monochrome Web Remote + Word/Email Studio + /admin Console
│   ├── safety.py               # Risk levels, spoken/button confirmations & JSONL audit log
│   ├── undo.py                 # Reversible file, Word doc & registry ledger
│   ├── memory.py               # DPAPI-encrypted SQLite long-term memory
│   ├── routines.py             # Smart reminders, recurring schedules & Quiet Hours
│   ├── research.py             # Isolated SSRF-safe Deep Research + code quote verification
│   ├── plugins.py              # Fault-isolated single-file plugin loader
│   ├── analytics.py            # Time-saved & ROI calculator
│   ├── packs.py                # Accessibility, Elder-Care, Business & Multilingual definitions
│   ├── secrets.py              # Windows DPAPI encryption wrapper
│   ├── telemetry.py            # Secret-scrubbed opt-in crash diagnostics
│   └── updater.py              # Semver GitHub release checker & SHA-256 verifier
├── plugins/                    # Drop-in plugins (_template.py, pomodoro_focus.py)
├── packaging/                  # PyInstaller spec, Inno Setup script & build_release.py
└── tests/                      # Automated test suite across Phases 1–7 (v2.0.0)
```
