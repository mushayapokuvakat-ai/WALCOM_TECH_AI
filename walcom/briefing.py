"""Startup & Laptop-Wake Briefing Engine: Zimbabwe & Global 5-Sector News + Opt-In Email Digest.

Covers Education, Agriculture, Finance, Technology, and Mining in Zimbabwe and
beyond, combining fast Google News RSS feeds with DuckDuckGo News fallback, plus
an unread email summary ONLY when the user has enabled Email Consent in Settings.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup

from . import paths
from .email_client import EMAILS
from .settings import DEFAULT_BRIEFING_SECTORS, Settings
from .tools.base import done, tool
from .tools.files import wrap_untrusted

log = logging.getLogger("walcom.briefing")

SECTOR_QUERIES: dict[str, str] = {
    "education": "education universities schools STEM",
    "agriculture": "agriculture farming crops irrigation maize tobacco",
    "finance": "finance economy banking ZSE RBZ markets",
    "technology": "technology AI telecom digital innovation",
    "mining": "mining gold lithium platinum commodities",
}


def _cooldown_file() -> Path:
    return paths.data_dir() / "last_briefing.json"


def should_run_auto_briefing(cooldown_hours: int = 4) -> bool:
    f = _cooldown_file()
    if not f.exists():
        return True
    try:
        last_ts = float(json.loads(f.read_text(encoding="utf-8")).get("ts", 0))
        return (time.time() - last_ts) >= max(1, int(cooldown_hours)) * 3600
    except Exception:
        return True


def mark_briefing_ran() -> None:
    _cooldown_file().write_text(json.dumps({"ts": time.time()}), encoding="utf-8")


def fetch_sector_headlines(
    sector: str, country: str = "Zimbabwe", max_items: int = 3
) -> list[dict[str, str]]:
    sec_key = sector.strip().lower()
    keywords = SECTOR_QUERIES.get(sec_key, sec_key)
    query = f"{country} {keywords}".strip() if country.strip() else keywords

    headlines: list[dict[str, str]] = []
    # 1. Google News RSS (fast, localized, reliable)
    rss_url = (
        "https://news.google.com/rss/search?q="
        + urllib.parse.quote_plus(query)
        + "&hl=en-ZW&gl=ZW&ceid=ZW:en"
    )
    try:
        import xml.etree.ElementTree as ET

        with httpx.Client(timeout=6.5, follow_redirects=True) as client:
            r = client.get(rss_url)
            r.raise_for_status()
        root_el = ET.fromstring(r.text)
        for item in root_el.findall(".//item")[:max_items]:
            title = (item.findtext("title") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()[:22]
            if title:
                headlines.append({"title": title[:160], "published": pub})
    except Exception as e:
        log.debug("RSS news lookup failed for %s: %s", sec_key, e)

    # 2. DDGS fallback if RSS returned nothing
    if not headlines:
        try:
            from ddgs import DDGS

            for h in DDGS().text(f"{query} news", max_results=max_items):
                t = str(h.get("title") or "").strip()
                if t:
                    headlines.append({"title": t[:160], "published": "Recent"})
        except Exception:
            pass

    return headlines[:max_items]


def compile_executive_briefing(
    sectors: list[str] | None = None,
    country: str = "",
    include_emails: bool = True,
) -> dict[str, Any]:
    s = Settings.load()
    chosen_sectors = [x.strip().lower() for x in (sectors or s.briefing_sectors or DEFAULT_BRIEFING_SECTORS) if x.strip()]
    focus_country = (country.strip() or s.briefing_country or "Zimbabwe")

    news_by_sector: dict[str, list[dict[str, str]]] = {}
    for sec in chosen_sectors:
        news_by_sector[sec] = fetch_sector_headlines(sec, country=focus_country, max_items=2)
        # Also add 1 global headline for "and beyond" context
        intl = fetch_sector_headlines(sec, country="global", max_items=1)
        if intl and all(intl[0]["title"] != x["title"] for x in news_by_sector[sec]):
            news_by_sector[sec].append({"title": f"[Global] {intl[0]['title']}", "published": intl[0]["published"]})

    email_digest: dict[str, Any] = {"consent_enabled": bool(s.email_access_consent), "emails": []}
    if include_emails and s.email_access_consent:
        try:
            unread = EMAILS.fetch_inbox(unread_only=True, limit=4)
            email_digest["emails"] = [
                {"number": e.number, "from": e.sender, "subject": e.subject}
                for e in unread
            ]
        except Exception as e:
            email_digest["error"] = str(e)

    mark_briefing_ran()
    return {
        "country_focus": focus_country,
        "sectors": news_by_sector,
        "email_digest": email_digest,
    }


@tool(
    "get_sector_news_briefing",
    "Fetch current news updates across Education, Agriculture, Finance, Technology, and Mining in "
    "Zimbabwe and beyond (plus unread email summary if the user enabled Email Access in Settings).",
    params={
        "sectors": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional subset of ['education', 'agriculture', 'finance', 'technology', 'mining']",
        },
        "country": {"type": "string", "description": "Primary country focus (default 'Zimbabwe')"},
    },
)
def get_sector_news_briefing(sectors: list[str] | None = None, country: str = ""):
    report = compile_executive_briefing(sectors=sectors, country=country, include_emails=True)
    total_stories = sum(len(v) for v in report["sectors"].values())
    safe_json = wrap_untrusted(json.dumps(report, ensure_ascii=False, indent=2), "news_and_email_briefing")
    return done(
        f"Compiled {total_stories} current news headline(s) for {report['country_focus']} and beyond across {len(report['sectors'])} sector(s).",
        {"briefing": safe_json},
    )
