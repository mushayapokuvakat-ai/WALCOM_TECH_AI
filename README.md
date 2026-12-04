# WALCOM — Voice Control for Your Whole PC

**WALCOM** is a clean-room Windows desktop voice assistant built from scratch for hands-free control of your entire computer, hybrid Cloud + Offline operation, honest action verification, and commercial readiness.

## Capabilities (Phases 1–3)
- **Hybrid Cloud + Offline Brain (`HybridEngine`)**:
  - **Cloud primary**: Ultra-low latency Gemini Live (`google-genai`) with model-ladder failover and session resumption.
  - **Automatic Offline Failover**: Seamlessly switches to 100% local mode if Wi-Fi or cloud quota drops, and automatically reconnects when internet returns.
  - **16 GB RAM CPU-Optimized Local Stack**:
    - **Hearing**: Local CPU `faster-whisper` (`base` int8 with kernel warm-up + adaptive energy VAD).
    - **Thinking**: Instant zero-LLM `local_reflex` (<10 ms for single PC commands even without Ollama) + `OfflineChatAgent` (`Ollama` / OpenAI-compatible `/v1/chat/completions`, default `qwen2.5:3b` ~1.9 GB, dynamic 18-tool CPU budget, `<think>` filter, and duplicate-call guard).
    - **Speaking**: Neural `piper-tts` (~15× real-time on CPU, 1-click voice download in Settings) with automatic zero-download fallback to Windows SAPI.
- **Local `"Hey WALCOM"` Wake Word & Auto-Sleep**:
  - Sleeps after 2 minutes of silence; zero audio leaves your PC while sleeping. Supports one-breath wake + command (*"Hey WALCOM, open Calculator"*).
- **UI Automation ("Click by Name") & Voice Mouse Grid**:
  - `click_element`, `set_element_text`, `inspect_window_elements`, numbered `1–36` click-through `MouseGridOverlay` with zoom, and `mouse_action`.
- **Hands-Free Dictation Mode (`✍`) & Screen Vision**:
  - Continuous dictation with spoken punctuation and editing commands (`"new line"`, `"delete that"`, `"select all"`, `"stop dictation"`), plus `describe_screen` via Gemini Vision.
- **File Operations, Reversible Undo & Windows Settings**:
  - Full file/folder management with `undo_last_action`, Dark/Light theme toggle (undoable), Wi-Fi & Bluetooth control, 22 direct Windows Settings pages, clipboard tools, safety confirmation gate, `[UNTRUSTED_DATA]` boundary, and DPAPI secret storage.

## Quick Start
Double-click `run.bat` or run from PowerShell:
```powershell
cd walcom
.\.venv\Scripts\python.exe main.py
```

### Optional: Full Offline Conversational LLM (16 GB RAM CPU)
1. Install Ollama from https://ollama.com (or `winget install Ollama.Ollama`).
2. Pull the recommended lightweight CPU model (~1.9 GB):
   ```powershell
   ollama pull qwen2.5:3b
   ```
3. Open **⚙ Settings** in WALCOM → click **Test Brain** (and optionally **Download Neural Voice**).

## Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest
```
