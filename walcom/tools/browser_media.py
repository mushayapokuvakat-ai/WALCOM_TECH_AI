"""Direct YouTube playback, browser DOM accessibility wake-up, and Vision-coordinate clicking.

Solves two real-world desktop gaps:
  1. 'Play <song> on YouTube' resolves the actual YouTube video ID and opens the
     direct watch?v= URL so playback starts immediately (plus remembers results 1..10
     so 'play result 2' switches tracks cleanly).
  2. 'Click <anything>' inside Chrome/Edge/web apps wakes Chromium's accessibility
     tree via WM_GETOBJECT and falls back to Gemini Vision 0..1000 coordinate clicking
     for thumbnails, custom divs, and icons.
"""
from __future__ import annotations

import ctypes
import html
import json
import re
import time
import urllib.parse
import webbrowser

import httpx
import win32gui

from ..settings import Settings
from . import uia, vision, winapi
from .base import ask, done, failed, tool, unverified

_LAST_YOUTUBE_RESULTS: list[dict[str, str]] = []

WM_GETOBJECT = 0x003D
OBJID_CLIENT = -4


def wake_browser_accessibility(hwnd: int) -> None:
    """Nudge Chromium/Edge render widgets via WM_GETOBJECT so web links appear in Windows UIA."""
    if not hwnd or not win32gui.IsWindow(hwnd):
        return
    targets = [hwnd]

    def _enum_child(ch: int, _arg) -> bool:
        try:
            cls = win32gui.GetClassName(ch)
            if "Chrome_RenderWidgetHostHWND" in cls or "Internet Explorer_Server" in cls:
                targets.append(ch)
        except Exception:
            pass
        return True

    try:
        win32gui.EnumChildWindows(hwnd, _enum_child, None)
    except Exception:
        pass

    res = ctypes.c_size_t(0)
    for h in targets:
        try:
            ctypes.windll.user32.SendMessageTimeoutW(
                h, WM_GETOBJECT, 0, OBJID_CLIENT, 0x0002, 150, ctypes.byref(res)
            )
        except Exception:
            pass


def search_youtube_videos(query: str, max_results: int = 8) -> list[dict[str, str]]:
    """Return [{'video_id': '...', 'title': '...', 'url': '...'}, ...] without an API key."""
    q = query.strip()
    if not q:
        return []
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    # 1. Direct YouTube search page ytInitialData extraction (~350 ms)
    try:
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
        with httpx.Client(timeout=8.0, follow_redirects=True, headers=headers) as client:
            r = client.get(url)
            r.raise_for_status()
            page = r.text
        pattern = re.compile(
            r'"videoRenderer":\{"videoId":"([A-Za-z0-9_\-]{11})".*?"title":\{"runs":\[\{"text":"((?:\\.|[^"\\])+)"',
            flags=re.DOTALL,
        )
        for vid, raw_title in pattern.findall(page):
            if vid in seen:
                continue
            seen.add(vid)
            try:
                title = json.loads(f'"{raw_title}"')
            except Exception:
                title = html.unescape(raw_title)
            found.append(
                {
                    "video_id": vid,
                    "title": title[:120],
                    "url": f"https://www.youtube.com/watch?v={vid}",
                }
            )
            if len(found) >= max_results:
                return found

        # Simpler videoId fallback if YouTube altered title JSON nesting
        if not found:
            for vid in re.findall(r'"videoId":"([A-Za-z0-9_\-]{11})"', page):
                if vid not in seen:
                    seen.add(vid)
                    found.append(
                        {
                            "video_id": vid,
                            "title": f"{q} ({vid})",
                            "url": f"https://www.youtube.com/watch?v={vid}",
                        }
                    )
                    if len(found) >= max_results:
                        return found
    except Exception:
        pass

    # 2. DuckDuckGo video/web fallback
    try:
        from ddgs import DDGS

        for h in DDGS().text(f"site:youtube.com/watch {q}", max_results=max_results):
            href = str(h.get("href") or "")
            m = re.search(r"[?&]v=([A-Za-z0-9_\-]{11})", href)
            if m and m.group(1) not in seen:
                vid = m.group(1)
                seen.add(vid)
                found.append(
                    {
                        "video_id": vid,
                        "title": str(h.get("title") or q).replace(" - YouTube", "")[:120],
                        "url": f"https://www.youtube.com/watch?v={vid}",
                    }
                )
    except Exception:
        pass
    return found[:max_results]


@tool(
    "play_youtube",
    "Find and immediately play a song, music video, lecture, or video on YouTube by opening the direct "
    "watch stream (not just a search results page). Use whenever the user says 'play <song/video> on YouTube'.",
    params={
        "query": {"type": "string", "description": "Song, artist, or video title to play"},
        "result_number": {"type": "integer", "description": "Which match to play (1 = top match, default 1)"},
    },
    required=("query",),
)
def play_youtube(query: str, result_number: int = 1):
    global _LAST_YOUTUBE_RESULTS
    clean = query.strip()
    if not clean:
        return ask("Which song or video should I play on YouTube?")

    results = search_youtube_videos(clean, max_results=8)
    if not results:
        fallback = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(clean)
        webbrowser.open(fallback, new=2)
        return unverified(
            f"Couldn't resolve a direct YouTube video ID for '{clean}', so I opened the YouTube search page."
        )

    _LAST_YOUTUBE_RESULTS = results
    idx = max(1, min(int(result_number or 1), len(results))) - 1
    chosen = results[idx]
    webbrowser.open(chosen["url"], new=2)
    alts = [f"{i + 1}. {r['title']}" for i, r in enumerate(results[:5])]
    return done(
        f"Playing '{chosen['title']}' on YouTube.",
        {"playing": chosen, "alternatives": alts},
    )


@tool(
    "select_youtube_result",
    "Switch to another numbered result (1–8) from the most recent YouTube search.",
    params={"result_number": {"type": "integer", "description": "1-based result index"}},
    required=("result_number",),
)
def select_youtube_result(result_number: int):
    if not _LAST_YOUTUBE_RESULTS:
        return ask("No recent YouTube search list is active — tell me what song or video to play.")
    idx = int(result_number or 1) - 1
    if not (0 <= idx < len(_LAST_YOUTUBE_RESULTS)):
        return ask(f"Choose a number between 1 and {len(_LAST_YOUTUBE_RESULTS)}.")
    chosen = _LAST_YOUTUBE_RESULTS[idx]
    webbrowser.open(chosen["url"], new=2)
    return done(f"Switched to '{chosen['title']}' on YouTube.", chosen)


@tool(
    "click_on_screen",
    "Smart visual & web clicker: clicks ANY visible link, video thumbnail, icon, tab, or text on screen. "
    "First wakes browser accessibility (UIA), and if not exposed as a Windows control, uses Gemini Vision "
    "to locate the exact pixel center on screen and click it.",
    params={
        "target_description": {
            "type": "string",
            "description": "What to click on screen, e.g. 'the second video thumbnail', 'Sign in', 'Subscribe button'",
        },
        "click_type": {"type": "string", "enum": ["left", "double", "right"], "description": "Default left"},
    },
    required=("target_description",),
)
def click_on_screen(target_description: str, click_type: str = "left"):
    desc = target_description.strip()
    if not desc:
        return ask("What on the screen should I click?")

    # Step 1: Wake browser DOM accessibility on the active external window and try fast UIA match
    w = winapi.target_window()
    if w is not None:
        winapi.bring_to_front(w.hwnd)
        wake_browser_accessibility(w.hwnd)
        time.sleep(0.18)
        try:
            elems = uia.scan_window_elements(w.hwnd, max_items=260)
            matches = uia.match_elements(elems, desc)
            if matches:
                cx, cy = matches[0].center
                ctype = (click_type or "left").lower()
                winapi.mouse_click(
                    button="right" if ctype == "right" else "left",
                    x=cx,
                    y=cy,
                    double=(ctype == "double"),
                )
                return done(
                    f"Clicked '{matches[0].name}' in {w.title}.",
                    matches[0].describe(),
                )
        except Exception:
            pass

    # Step 2: Gemini Vision 0..1000 coordinate locator fallback
    api_key = Settings.load().api_key
    if not api_key:
        return ask(
            f"Couldn't find an accessible control named '{desc}', and Vision click requires a cloud API key. "
            "Say 'show mouse grid' to click by number offline."
        )

    sw, sh = winapi.screen_size()
    try:
        jpeg, _dims = vision.capture_region_jpeg(0, 0, sw, sh, max_width=1600)
    except Exception as e:
        return failed(f"Screen capture failed: {e}")

    from google import genai
    from google.genai import types

    prompt = (
        "Locate the center of the UI element, link, thumbnail, or text described below on this screenshot.\n"
        "Use normalized coordinates from 0 to 1000 where (0,0) is top-left and (1000,1000) is bottom-right.\n"
        "Reply ONLY with a single JSON object:\n"
        '{"found": true, "x_1000": 500, "y_1000": 320, "label": "matched item"} '
        'or {"found": false, "reason": "not visible"}\n'
        f"Target to click: {desc}"
    )

    client = genai.Client(api_key=api_key)
    for model in vision.VISION_MODELS:
        try:
            resp = client.models.generate_content(
                model=model,
                contents=[types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"), prompt],
            )
            raw = (resp.text or "").strip()
            m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            if not m:
                continue
            obj = json.loads(m.group(0))
            if not obj.get("found"):
                return ask(f"I looked at the screen but couldn't see '{desc}' ({obj.get('reason', 'not visible')}).")
            x_norm = max(0.0, min(1000.0, float(obj["x_1000"])))
            y_norm = max(0.0, min(1000.0, float(obj["y_1000"])))
            px = round((x_norm / 1000.0) * max(1, sw - 1))
            py = round((y_norm / 1000.0) * max(1, sh - 1))
            ctype = (click_type or "left").lower()
            gx, gy = winapi.mouse_click(
                button="right" if ctype == "right" else "left",
                x=px,
                y=py,
                double=(ctype == "double"),
            )
            return done(
                f"Located and clicked '{obj.get('label') or desc}' at ({gx}, {gy}).",
                {"x": gx, "y": gy, "method": "vision", "model": model},
            )
        except Exception:
            continue

    return failed(f"Couldn't visually locate '{desc}' on screen. Try 'show mouse grid'.")
