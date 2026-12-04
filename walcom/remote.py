"""Authenticated LAN Phone Companion Server for WALCOM.

Lets the user control WALCOM from their phone over local Wi-Fi via a QR code or
6-digit PIN. Protected by constant-time token comparison, HttpOnly session
cookies, and PIN brute-force rate limiting.
"""
from __future__ import annotations

import hmac
import html
import http.cookies
import json
import secrets as py_secrets
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable


def detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"


MOBILE_HTML = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>WALCOM Remote</title>
<style>
  body { background:#0b1120; color:#e2e8f0; font-family:system-ui,-apple-system,sans-serif; margin:0; padding:16px; }
  h1 { font-size:18px; margin:0 0 4px; letter-spacing:0.6px; }
  #status { font-size:12px; color:#38bdf8; margin-bottom:14px; }
  .row { display:flex; gap:8px; margin-bottom:12px; }
  input { flex:1; background:#1e293b; color:#f8fafc; border:1px solid #334155; border-radius:10px; padding:12px; font-size:15px; }
  button { background:#1e293b; color:#f1f5f9; border:1px solid #334155; border-radius:10px; padding:11px 14px; font-weight:600; font-size:14px; cursor:pointer; }
  button.primary { background:#2563eb; border-color:#3b82f6; color:#fff; }
  .grid { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin-bottom:14px; }
  #confirmBox { display:none; background:#450a0a; border:1px solid #ef4444; border-radius:10px; padding:12px; margin-bottom:12px; }
  #feed { display:flex; flex-direction:column; gap:8px; }
  .item { background:#162033; border:1px solid #26334d; border-radius:9px; padding:9px 11px; font-size:13px; }
  .who { font-size:11px; font-weight:700; color:#94a3b8; }
</style>
</head><body>
  <h1>WALCOM Phone Remote</h1>
  <div id="status">Connected</div>

  <div id="confirmBox">
    <div id="confirmPrompt" style="font-weight:700;margin-bottom:8px;"></div>
    <div class="row">
      <button style="background:#16a34a;border-color:#22c55e;flex:1" onclick="answerConfirm(true)">Confirm</button>
      <button style="background:#dc2626;border-color:#ef4444;flex:1" onclick="answerConfirm(false)">Cancel</button>
    </div>
  </div>

  <div class="row">
    <input id="cmd" placeholder="Speak or type command…" onkeydown="if(event.key==='Enter')sendCmd()">
    <button class="primary" onclick="sendCmd()">Send</button>
  </div>

  <div class="grid">
    <button onclick="quick('vol_down')">🔉 Vol −</button>
    <button onclick="quick('mute')">🔇 Mute</button>
    <button onclick="quick('vol_up')">🔊 Vol +</button>
    <button onclick="quick('play_pause')">⏯ Play</button>
    <button onclick="quick('next')">⏭ Next</button>
    <button onclick="quick('undo')">↩ Undo</button>
  </div>

  <div id="feed"></div>

<script>
async function sendCmd(){
  const el = document.getElementById('cmd');
  const text = el.value.trim();
  if(!text) return;
  el.value = '';
  await fetch('/api/command', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text})});
  poll();
}
async function quick(action){
  await fetch('/api/quick', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({action})});
  poll();
}
async function answerConfirm(approved){
  await fetch('/api/confirm', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({approved})});
  poll();
}
async function poll(){
  try {
    const r = await fetch('/api/state');
    if(!r.ok) return;
    const d = await r.json();
    document.getElementById('status').textContent = d.status || 'Ready';
    const cb = document.getElementById('confirmBox');
    if(d.confirm_prompt){
      cb.style.display = 'block';
      document.getElementById('confirmPrompt').textContent = '⚠ ' + d.confirm_prompt;
    } else {
      cb.style.display = 'none';
    }
    const feed = document.getElementById('feed');
    feed.innerHTML = (d.feed || []).slice().reverse().map(it =>
      `<div class="item"><div class="who">${it.label}</div>${it.text}</div>`
    ).join('');
  } catch(e){}
}
setInterval(poll, 1500);
poll();
</script>
</body></html>
"""

PIN_LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pair WALCOM</title>
<style>
  body { background:#0b1120; color:#e2e8f0; font-family:system-ui,sans-serif; display:flex; align-items:center; justify-content:center; height:90vh; margin:0; }
  form { background:#111827; border:1px solid #1e293b; border-radius:14px; padding:24px; width:280px; text-align:center; }
  input { width:100%; box-sizing:border-box; padding:12px; font-size:20px; text-align:center; letter-spacing:4px; border-radius:8px; border:1px solid #334155; background:#1e293b; color:#fff; margin:12px 0; }
  button { width:100%; padding:12px; background:#2563eb; color:#fff; border:none; border-radius:8px; font-weight:700; font-size:15px; }
</style></head><body>
<form method="POST" action="/pair">
  <h2 style="margin:0 0 6px;font-size:18px;">Pair with WALCOM</h2>
  <div style="font-size:12px;color:#94a3b8;">Enter the 6-digit PIN shown on your PC</div>
  <input name="pin" inputmode="numeric" maxlength="6" placeholder="000000" required>
  <button type="submit">Pair Phone</button>
</form></body></html>
"""


QUICK_ACTION_COMMANDS: dict[str, tuple[str, dict[str, Any]]] = {
    "vol_down": ("change_volume", {"amount": -10}),
    "vol_up": ("change_volume", {"amount": 10}),
    "mute": ("mute", {"state": "toggle"}),
    "play_pause": ("media_control", {"action": "play_pause"}),
    "next": ("media_control", {"action": "next"}),
    "undo": ("undo_last_action", {}),
}


class PhoneDashboardServer:
    def __init__(
        self,
        on_command: Callable[[str], None],
        on_quick_tool: Callable[[str, dict[str, Any]], dict[str, Any]],
        on_confirm_answer: Callable[[bool], None],
        host: str = "0.0.0.0",
        port: int = 8765,
    ) -> None:
        self.on_command = on_command
        self.on_quick_tool = on_quick_tool
        self.on_confirm_answer = on_confirm_answer
        self.host = host
        self.port = port

        self.pair_token = py_secrets.token_urlsafe(20)
        self.pin = f"{py_secrets.randbelow(900000) + 100000:06d}"
        self.session_secret = py_secrets.token_urlsafe(28)

        self._failed_pins = 0
        self._lockout_until = 0.0
        self._lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

        self.status_text = "Ready"
        self.confirm_prompt = ""
        self._feed: list[dict[str, str]] = []

    @property
    def is_running(self) -> bool:
        return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    @property
    def bound_port(self) -> int:
        return int(self._httpd.server_address[1]) if self._httpd else self.port

    def pairing_url(self) -> str:
        ip = detect_lan_ip()
        return f"http://{ip}:{self.bound_port}/?pair={self.pair_token}"

    def record_feed(self, label: str, text: str) -> None:
        with self._lock:
            self._feed.append({"label": html.escape(label), "text": html.escape(text[:260])})
            if len(self._feed) > 25:
                self._feed = self._feed[-25:]

    # ── pure HTTP routing (used by socket server AND sandbox unit tests) ──
    def _check_auth(self, headers: dict[str, str]) -> bool:
        hdr = headers.get("X-Walcom-Session") or headers.get("x-walcom-session") or ""
        if hdr and hmac.compare_digest(hdr, self.session_secret):
            return True
        raw_cookie = headers.get("Cookie") or headers.get("cookie") or ""
        if raw_cookie:
            jar = http.cookies.SimpleCookie()
            jar.load(raw_cookie)
            morsel = jar.get("walcom_sess")
            if morsel and hmac.compare_digest(morsel.value, self.session_secret):
                return True
        return False

    def dispatch_request(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        body: str = "",
    ) -> tuple[int, dict[str, str], bytes]:
        hdrs = headers or {}
        authed = self._check_auth(hdrs)
        session_cookie = f"walcom_sess={self.session_secret}; Path=/; HttpOnly; SameSite=Strict"

        if method.upper() == "GET":
            parsed = urllib.parse.urlparse(path)
            qs = urllib.parse.parse_qs(parsed.query)
            pair_vals = qs.get("pair") or []
            if pair_vals and hmac.compare_digest(pair_vals[0], self.pair_token):
                return 302, {"Set-Cookie": session_cookie, "Location": "/"}, b""

            if parsed.path == "/api/state":
                if not authed:
                    return 401, {"Content-Type": "application/json"}, b'{"error":"unauthorized"}'
                with self._lock:
                    feed_copy = list(self._feed)
                payload = json.dumps(
                    {"status": self.status_text, "confirm_prompt": self.confirm_prompt, "feed": feed_copy},
                    ensure_ascii=False,
                ).encode("utf-8")
                return 200, {"Content-Type": "application/json; charset=utf-8"}, payload

            markup = MOBILE_HTML if authed else PIN_LOGIN_HTML
            return 200, {"Content-Type": "text/html; charset=utf-8"}, markup.encode("utf-8")

        # POST
        if path == "/pair":
            now = time.monotonic()
            if now < self._lockout_until:
                return 429, {"Content-Type": "text/html; charset=utf-8"}, b"<h3>Too many failed attempts.</h3>"
            form = urllib.parse.parse_qs(body)
            pin = (form.get("pin") or [""])[0].strip()
            if hmac.compare_digest(pin, self.pin):
                self._failed_pins = 0
                return 302, {"Set-Cookie": session_cookie, "Location": "/"}, b""
            self._failed_pins += 1
            if self._failed_pins >= 5:
                self._lockout_until = now + 60.0
            return 403, {"Content-Type": "text/html; charset=utf-8"}, PIN_LOGIN_HTML.encode("utf-8")

        if not authed:
            return 401, {"Content-Type": "application/json"}, b'{"error":"unauthorized"}'

        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            data = {}

        if path == "/api/command":
            txt = str(data.get("text") or "").strip()
            if txt:
                self.on_command(txt)
            return 200, {"Content-Type": "application/json"}, b'{"ok":true}'

        if path == "/api/quick":
            act = str(data.get("action") or "")
            mapping = QUICK_ACTION_COMMANDS.get(act)
            if mapping is None:
                return 400, {"Content-Type": "application/json"}, b'{"error":"unknown quick action"}'
            out = self.on_quick_tool(mapping[0], mapping[1])
            return 200, {"Content-Type": "application/json"}, json.dumps({"ok": True, "result": out}).encode("utf-8")

        if path == "/api/confirm":
            self.on_confirm_answer(bool(data.get("approved")))
            return 200, {"Content-Type": "application/json"}, b'{"ok":true}'

        return 404, {"Content-Type": "application/json"}, b'{"error":"not found"}'

    def start(self) -> None:
        if self.is_running:
            return
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return

            def _respond(self, method: str, body: str = "") -> None:
                hdrs = {k: v for k, v in self.headers.items()}
                code, out_hdrs, out_body = parent.dispatch_request(method, self.path, hdrs, body)
                self.send_response(code)
                for k, v in out_hdrs.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(out_body)))
                self.end_headers()
                if out_body:
                    self.wfile.write(out_body)

            def do_GET(self) -> None:  # noqa: N802
                self._respond("GET")

            def do_POST(self) -> None:  # noqa: N802
                length = min(int(self.headers.get("Content-Length") or 0), 16384)
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                self._respond("POST", raw)

        self._httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="walcom-remote", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
