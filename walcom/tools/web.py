"""Opening websites and searches in the user's default browser."""
from __future__ import annotations

import urllib.parse
import webbrowser

from .base import ask, tool, unverified

SITES = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "images": "https://www.google.com/search?tbm=isch&q={q}",
    "news": "https://news.google.com/search?q={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "amazon": "https://www.amazon.com/s?k={q}",
    "bing": "https://www.bing.com/search?q={q}",
}


@tool("open_website",
      "Open a website in the default browser, e.g. 'youtube.com' or 'https://bbc.com/news'.",
      params={"url": {"type": "string", "description": "Address; https:// is added if missing"}},
      required=("url",))
def open_website(url: str):
    u = url.strip()
    if not u:
        return ask("Which website?")
    if "://" not in u:
        u = "https://" + u
    scheme = urllib.parse.urlparse(u).scheme.lower()
    if scheme not in ("http", "https"):
        return ask(f"I only open web addresses (http/https), not '{scheme}:' links.")
    webbrowser.open(u, new=2)
    return unverified(f"Opened {u} in the browser.")


@tool("search_web_in_browser",
      "Show search results in the browser (Google, YouTube, Maps, images, news, Wikipedia, Amazon). "
      "Use when the user wants to SEE results; to just answer a question, use your own search.",
      params={"query": {"type": "string"},
              "site": {"type": "string", "enum": list(SITES), "description": "Default google"}},
      required=("query",))
def search_web_in_browser(query: str, site: str = "google"):
    tpl = SITES.get((site or "google").lower(), SITES["google"])
    url = tpl.format(q=urllib.parse.quote_plus(query))
    webbrowser.open(url, new=2)
    return unverified(f"Opened {site or 'google'} results for '{query}'.")
