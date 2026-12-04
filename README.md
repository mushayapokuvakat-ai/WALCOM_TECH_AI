# 🎙️ WALCOM TECH AI (`v1.0.0`)
### Voice Control for Your Entire Windows PC — Online, Offline, Accessible & Enterprise-Ready

**WALCOM** is a clean-room, commercial-ready real-time voice AI desktop assistant for Windows 10/11. Built from the ground up, WALCOM lets anyone operate their **entire computer by voice** — apps, UI buttons, forms, mouse, continuous dictation, files, system settings, messaging, and code-verified research — with **automatic offline failover** and **strict human-in-the-loop safety**.

---

## ✨ Key Highlights

| Capability | What WALCOM Does |
|---|---|
| 🧠 **Hybrid Cloud + Offline Brain** | Uses **Gemini Live** (`google-genai`) for ~0.4 s real-time voice when online, and **automatically fails over** to 100% local CPU speech (`faster-whisper` + `local_reflex` / `Ollama` + neural `piper-tts` / Windows SAPI) if Wi-Fi or cloud quota drops — reconnecting automatically when internet returns. |
| 💤 **Local `"Hey WALCOM"` Wake Word** | Sleeps after 2 minutes of silence; **zero audio leaves your PC while sleeping**. Supports one-breath wake + command (*"Hey WALCOM, open Calculator"*). |
| 🖱️ **UI Automation ("Click by Name")** | Reads Windows' native `IUIAutomation` accessibility tree (`UIAutomationCore.dll`) to click buttons, links, tabs, menus, checkboxes, and fill search/form fields in any app by spoken name (`click_element`, `set_element_text`). |
| 🔢 **Voice Mouse Grid (`1–36` + Zoom)** | Click-through translucent 6×6 numbered overlay (`show_mouse_grid`, `zoom_mouse_grid`, `click_mouse_grid`) for canvases, web apps, or legacy software without accessible labels. |
| ✍️ **Hands-Free Dictation Mode** | Continuous speech-to-text straight into Word, Notepad, Gmail, WhatsApp, or VS Code with spoken punctuation and editing commands (*"new line"*, *"new paragraph"*, *"delete that"*, *"select all"*, *"save file"*, *"stop dictation"*). |
| 👁️ **Screen Reading & Vision** | `read_active_window` (100% offline UIA screen-reader narration) and `describe_screen` (Gemini Vision analysis of dialogs, charts, and layouts). |
| 📂 **File Control & Reversible Undo** | Search, read, write, copy, move/rename, and safely trash files/folders — plus `undo_last_action` (*"undo that"*) to reverse file moves, edits, deletions, generated invoices, and Windows theme changes. |
| 🛡️ **Verified Outcomes & Safety Gate** | Every tool reports `done` (verified on OS), `unverified` (sent, cannot read back), `failed`, or `ask`. Sensitive & critical actions (`delete_file`, `send_whatsapp_message`, `disable_wireless`, `shutdown_pc`) require **human confirmation** (spoken phrase/code word, HUD click, or Phone click) and write to `audit.jsonl`. |
| 🔐 **DPAPI Encryption & Prompt-Injection Boundary** | API keys, personal memory (`memory.sqlite3`), agenda (`agenda.sqlite3`), and business CRM (`crm.sqlite3`) are encrypted at rest with **Windows DPAPI** tied to your Windows login. External files, emails, clipboard, and web pages are isolated inside `[UNTRUSTED_DATA]` markers. |
| 📱 **Phone Companion Remote & `/admin` Console** | Pair any smartphone over local Wi-Fi via **QR code or 6-digit PIN** (`HttpOnly; SameSite=Strict` cookies + brute-force lockout) to control your PC remotely, approve safety prompts, view **ROI Hours-Saved Analytics**, and check **Elder-Care Wellness**. |

---

## 🎯 Built-In Experience Packs (Phase 6)

Switch packs anytime in **⚙ Settings**, on the **`/admin` Web Console**, or by voice (*"Switch to Elder-Care mode"*):

1. **⚡ General Everyday Pack** — Balanced modern dark HUD for daily PC control, dictation, files, reminders, weather, calendar, email, WhatsApp, and cited background research.
2. **♿ Accessibility Pack (Blind / Low-Vision / Motor)** — WCAG AAA pure-black/high-contrast large-print HUD theme, linear screen-reader harmony (NVDA / JAWS / Windows Narrator friendly), adjustable speech rate, and offline `read_active_window` narration.
3. **👵 Elder-Care & Independent Living Pack** — Simplified **Big-Button Senior Bar** (*Read Screen*, *Check Scam*, *Check-In*, *Reminders*), deterministic **Scam & Phishing Guardian** (`check_for_scam` catches OTP harvesting, gift-card/crypto demands, AnyDesk lures, and suspicious links), and Family Care Wellness logs.
4. **💼 Small Business & Freelancer Pack** — DPAPI-encrypted local **Voice CRM** (`add_client_contact`, `log_client_note`, `list_client_followups`), print-ready **HTML Invoice & Quote Generator** (`generate_invoice` with VAT/tax calculation), and **Time-Saved ROI Analytics** (`get_roi_summary`).

### 🌍 Multilingual & South African Language Support
Supports automatic spoken-language matching plus explicit preference for **English**, **isiZulu**, **isiXhosa**, **Afrikaans**, **Sesotho**, **Setswana**, **Sepedi**, **Kiswahili**, **French**, **Portuguese**, **Spanish**, and **Arabic**.

---

## 🔬 Deep Research That Verifies Quotes in Code

Say *"Research solar battery pricing in South Africa for 3 minutes"* and keep talking while WALCOM's isolated background research engine works:
- **Zero memory or tool access** inside the research worker (immune to web prompt-injection exfiltration).
- **SSRF-guarded fetcher** validates DNS IPs before connecting and across every redirect (blocking loopback, RFC1918 LAN, and `169.254.169.254` metadata endpoints).
- **Code-enforced quote verification**: every extracted quote is checked *verbatim in Python code* against the saved page text before being cited as `[1]`, `[2]`, etc., producing an auditable Markdown report in `%APPDATA%\WALCOM\reports\`.

---

## 🚀 Quick Start

### Option A — Customer Standalone App (No Python Needed)
1. Unzip `WALCOM-Windows-x64-v1.0.0.zip` (or run `WALCOM-Setup-1.0.0.exe`).
2. Double-click **`WALCOM.exe`**.
3. Follow the **3-Step Welcome Wizard**: enter your name & city, paste a free [Gemini API key](https://aistudio.google.com/apikey), and verify your mic with the live green **Test Microphone** meter.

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
Direct offline commands (*open app*, *volume*, *window snap*, *mouse grid*, *dictation*, *dark mode*, *undo*) already work offline out of the box via WALCOM's built-in **Local Reflex** engine. To unlock full multi-step reasoning and Q&A while offline:
```powershell
winget install Ollama.Ollama
ollama pull qwen2.5:3b
```
Then open **⚙ Settings → Test Brain** (and optionally click **Download Neural Voice** for neural Piper TTS).

---

## 📦 Building `WALCOM.exe` & Distributable Package

```powershell
.\.venv\Scripts\python.exe packaging\build_release.py
```
This runs the 42-test automated suite, generates `packaging\walcom.ico`, compiles `dist\WALCOM\WALCOM.exe` via PyInstaller, creates `dist\WALCOM-Windows-x64-v1.0.0.zip` (+ `.sha256` checksum), and builds `dist\WALCOM-Setup-1.0.0.exe` if [Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed.

---

## 🧩 Extending WALCOM with Single-File Plugins

Copy `plugins/_template.py` to `plugins/my_skill.py` (or `%APPDATA%\WALCOM\plugins\my_skill.py`):

```python
from walcom.plugins import plugin_tool
from walcom.tools.base import Risk, done

@plugin_tool("my_custom_action", "Describe when WALCOM should call this tool.", risk=Risk.SAFE)
def my_custom_action():
    return done("Verified action completed!")
```

---

## 🧪 Automated Test Suite

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
Covers DPAPI secret/DB encryption, Gemini Live & OpenAI tool-schema validation across all **84+ tools**, safety gate & policy lock enforcement, reversible undo chains, UIA matching, mouse grid math, dictation commands, CPU tool budgeting, wake-word homophones, SSRF blocking, code quote verification, scam detection, CRM/invoicing, QR/PIN session security, and offscreen Qt UI rendering.

---

## 📂 Project Structure

```text
WALCOM_TECH_AI/
├── main.py                     # Desktop entry point (DPI awareness, crash hooks, onboarding, HUD)
├── run.bat                     # One-click developer launcher
├── requirements.txt            # Runtime dependencies (all commercial-friendly licences)
├── DOCS.md                     # Architecture, Phone Remote, Setup & Offline Brain guide
├── walcom/
│   ├── engine/                 # HybridEngine, Gemini Live, OfflineEngine, Whisper/Piper, Ollama, Wake Word
│   ├── tools/                  # 84+ verified PC, UIA, Grid, Vision, File, Media, Settings, Companion & Vertical tools
│   ├── ui/                     # PySide6 Command HUD, Onboarding, Settings, Companion Hub, Mouse Grid, QR Remote
│   ├── safety.py               # Risk levels, spoken/button confirmations & JSONL audit log
│   ├── undo.py                 # Reversible file & registry ledger
│   ├── memory.py               # DPAPI-encrypted SQLite long-term memory
│   ├── routines.py             # Smart reminders, recurring schedules & Quiet Hours
│   ├── research.py             # Isolated SSRF-safe Deep Research + code quote verification
│   ├── remote.py               # Authenticated LAN Phone Remote + /admin ROI & Care Console
│   ├── plugins.py              # Fault-isolated single-file plugin loader
│   ├── analytics.py            # Time-saved & ROI calculator
│   ├── packs.py                # Accessibility, Elder-Care, Business & Multilingual definitions
│   ├── secrets.py              # Windows DPAPI encryption wrapper
│   ├── telemetry.py            # Secret-scrubbed opt-in crash diagnostics
│   └── updater.py              # Semver GitHub release checker & SHA-256 verifier
├── plugins/                    # Drop-in plugins (_template.py, pomodoro_focus.py)
├── packaging/                  # PyInstaller spec, Inno Setup script & build_release.py
└── tests/                      # 42 automated tests across Phases 1–6
```
