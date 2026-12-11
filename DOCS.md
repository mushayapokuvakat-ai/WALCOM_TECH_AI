# WALCOM (`v2.0.0`) — System Architecture, Tutor, Opt-In Email & Remote Control Guide

## 1. Architecture Overview
WALCOM (`WALCOM TECH AI™`) is a clean-room Windows desktop voice and gesture AI system built exclusively on permissive commercial-friendly licences (`Apache-2.0`, `MIT`, `BSD`, `PSF`, `LGPL-3.0`):
- **`walcom/engine/`**: `HybridEngine` orchestrating `LiveEngine` (Gemini Live cloud audio + tool calling) and `OfflineEngine` (CPU `faster-whisper` + `local_reflex` / `Ollama` + neural `piper-tts` / Windows SAPI), plus local `"Hey WALCOM"` wake-word standby.
- **`walcom/ui/`**: Pure **White-on-Black (`#000000` / `#FFFFFF`)** typographic PySide6 Command HUD featuring a **60-FPS Procedural `GestureCoreWidget`** (zero icons, zero emojis), Workspace Hub (`TUTOR`, `MAIL`, `MEMORY`, `ROUTINES`, `RESEARCH`, `PLUGINS`), Tabbed Settings, Onboarding Wizard, and Numbered `1–36` Mouse Grid.
- **`walcom/tutor.py` & `walcom/tools/tutor_tools.py`**: Multi-format document syllabus extractor (`.pdf`, `.docx`, `.pptx`, `.txt`, `.md`), real-time voice tutoring prompt injector (`TUTOR.prompt_context()`), oral/multiple-choice quiz generator, and Word (`.docx`) revision-guide exporter.
- **`walcom/email_client.py` & `walcom/tools/email_tools.py`**: Strict opt-in (`email_access_consent`) IMAP/SMTP + Classic Outlook MAPI client with an interactive `Compile -> Edit -> Confirm Send` draft state machine (`EmailDraft`).
- **`walcom/briefing.py`**: Startup and Windows lid-open wake (`WM_POWERBROADCAST`) executive briefing across **Education, Agriculture, Finance, Technology, and Mining** in **Zimbabwe and beyond**, combined with an unread email digest when opted in.
- **`walcom/tools/browser_media.py`**: Direct YouTube `videoId` stream resolver (`play_youtube`, `select_youtube_result`) and smart `click_on_screen` (`WM_GETOBJECT` Chromium DOM accessibility wake-up + Gemini Vision `0..1000` pixel locator fallback).
- **`walcom/tools/enterprise.py`**: Headless/live Microsoft Word (`.docx`) Studio (`write_word_document`), Corporate Meeting Minutes Generator (`create_meeting_minutes`), Excel (`.xlsx`) & CSV Data Analyst (`analyze_spreadsheet`), and Local Company Folder SOP Cited Q&A (`ask_company_knowledge_base`).
- **`walcom/remote.py` & `walcom/tunnel.py`**: Authenticated Local Wi-Fi QR/PIN Remote + **Anywhere Internet HTTPS Tunnel** (`cloudflared`) + optional **Private Telegram Bot Bridge**, including remote Word (`.docx`) authoring and staged email draft editing.
- **`walcom/gestures.py`**: 100% local CPU OpenCV touchless webcam motion classifier (`PALM_HOLD`, `SWIPE_RIGHT`, `SWIPE_LEFT`) with zero frames saved or transmitted.
- **`walcom/safety.py` & `walcom/undo.py`**: Central `Gate` enforcing `SAFE` / `SENSITIVE` / `CRITICAL` risk levels, policy locks (`policy_lock_critical`, `guided_learning_only`), `audit.jsonl` logging, and reversible file/Word/registry undo.

---

## 2. Real-Time Student Document Tutor (`UPLOAD & TEACH`)
1. Click **`UPLOAD & TEACH`** on the HUD (or open **`HUB -> TUTOR`**, or say *"Open Desktop/Course.pdf and teach me"*).
2. WALCOM parses headings, chapters, or slides from `.pdf`, `.docx`, `.pptx`, `.txt`, or `.md` into numbered topics.
3. Active topic content is injected automatically into the live voice session so you can interrupt, ask clarifying questions, say *"Next topic"* (or swipe your hand right when webcam gestures are enabled), request a **Practice Quiz**, or click **`EXPORT DOCX NOTES`**.
4. Schools and universities can enable **Guided Learning Mode** (`SETTINGS -> GESTURES & POLICY` or `/admin` console) to enforce Socratic step-by-step coaching and block full copy-paste homework generation.

---

## 3. Strict Opt-In Email Reader & Draft Compiler
1. Email reading is **OFF by default** (`email_access_consent = False`).
2. To enable, open **`SETTINGS -> BRIEFING & EMAIL`**, check **`ALLOW WALCOM TO READ MY EMAILS AND COMPILE REPLIES / FORWARDS (OPT-IN)`**, and enter your email address + App Password (encrypted via Windows DPAPI) or select **Classic Outlook Desktop**.
3. When you ask WALCOM to reply to or forward an email, it calls `compile_email_response` to stage the draft (visible live in **`HUB -> MAIL`** and on the **Phone/Web Remote**), reads it back to you, applies any requested changes via `edit_compiled_email_draft`, and only sends after explicit confirmation (`send_compiled_email_draft`).

---

## 4. Local Wi-Fi & Anywhere-Internet Remote Control (`REMOTE`)
1. Click **`REMOTE`** on the HUD to view the Local Wi-Fi QR code and 6-digit PIN (`HttpOnly; SameSite=Strict` session cookies + 5-try brute-force lockout).
2. Click **`ENABLE INTERNET TUNNEL`** (or enable auto-start in Settings) to open an outbound encrypted `https://*.trycloudflare.com` tunnel so you can talk to WALCOM, write Word (`.docx`) documents on your laptop, and edit/forward emails from anywhere online as long as your laptop is connected to Wi-Fi.
3. For strict corporate/campus firewalls, configure an optional **Telegram Bot Token + Owner Chat ID** in **`SETTINGS -> GESTURES & POLICY`**.

---

## 5. Building & Distributing `WALCOM-Setup-2.0.0.exe`
```powershell
.\.venv\Scripts\python.exe packaging\build_release.py
```
Produces:
- `dist\WALCOM-Setup-2.0.0.exe` (+ `.sha256`) — One-click Windows installer wizard (Inno Setup)
- `dist\WALCOM-Windows-x64-v2.0.0.zip` (+ `.sha256`) — Portable standalone customer archive
