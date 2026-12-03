"""Windows system settings: Dark/Light theme (with undo), Wi-Fi, Bluetooth, Settings pages, Clipboard."""
from __future__ import annotations

import ctypes
import json
import subprocess
import time

import win32clipboard
import win32con

from ..undo import LEDGER
from . import winapi
from .base import Risk, ask, done, failed, tool, unverified
from .files import wrap_untrusted

CREATE_NO_WINDOW = 0x08000000
THEME_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"

SETTINGS_PAGES: dict[str, str] = {
    "wifi": "ms-settings:network-wifi",
    "network": "ms-settings:network-status",
    "vpn": "ms-settings:network-vpn",
    "bluetooth": "ms-settings:bluetooth",
    "display": "ms-settings:display",
    "night_light": "ms-settings:nightlight",
    "sound": "ms-settings:sound",
    "notifications": "ms-settings:notifications",
    "power": "ms-settings:powersleep",
    "battery": "ms-settings:batterysaver",
    "storage": "ms-settings:storagesense",
    "multitasking": "ms-settings:multitasking",
    "apps": "ms-settings:appsfeatures",
    "default_apps": "ms-settings:defaultapps",
    "datetime": "ms-settings:dateandtime",
    "language": "ms-settings:regionlanguage",
    "accessibility": "ms-settings:easeofaccess",
    "captions": "ms-settings:easeofaccess-closedcaptioning",
    "mouse": "ms-settings:mousetouchpad",
    "keyboard": "ms-settings:typing",
    "privacy": "ms-settings:privacy",
    "windows_update": "ms-settings:windowsupdate",
}


def _ps(script: str, timeout: int = 18) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


# ═══════════════════════════════════════════════════ Dark / Light theme ══
def _read_theme_light() -> tuple[int, int]:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, THEME_SUBKEY) as k:
        try:
            apps, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        except FileNotFoundError:
            apps = 1
        try:
            sys_v, _ = winreg.QueryValueEx(k, "SystemUsesLightTheme")
        except FileNotFoundError:
            sys_v = 1
    return int(apps), int(sys_v)


def _broadcast_theme_change() -> None:
    res = ctypes.c_size_t(0)
    ctypes.windll.user32.SendMessageTimeoutW(
        0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 1000, ctypes.byref(res)
    )


@tool(
    "set_windows_theme",
    "Switch Windows and apps between Dark mode and Light mode ('dark', 'light', or 'toggle'). Undoable.",
    params={"mode": {"type": "string", "enum": ["dark", "light", "toggle"]}},
    required=("mode",),
)
def set_windows_theme(mode: str):
    import winreg

    m = mode.strip().lower()
    if m not in ("dark", "light", "toggle"):
        return ask("Choose 'dark', 'light', or 'toggle'.")
    try:
        old_apps, old_sys = _read_theme_light()
        if m == "toggle":
            want_light = 0 if old_apps == 1 else 1
        else:
            want_light = 1 if m == "light" else 0

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, THEME_SUBKEY) as k:
            winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, want_light)
            winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, want_light)
        _broadcast_theme_change()
        now_apps, now_sys = _read_theme_light()
    except Exception as e:
        return failed(f"Couldn't change Windows theme: {e}")

    label = "Light" if want_light else "Dark"
    if now_apps == want_light and now_sys == want_light:
        LEDGER.record(
            "registry_dword",
            f"Switched Windows theme to {label}",
            {
                "subkey": THEME_SUBKEY,
                "values": {"AppsUseLightTheme": old_apps, "SystemUsesLightTheme": old_sys},
            },
        )
        return done(f"Switched Windows to {label} mode.")
    return unverified(f"Requested {label} mode, but registry reported {now_apps}/{now_sys}.")


# ═══════════════════════════════════════════════════ Wi-Fi & Bluetooth ══
_RADIO_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
"""


def _query_radios() -> dict[str, str]:
    script = (
        _RADIO_PS
        + "\n$out = @{}; foreach ($r in $radios) { $out[$r.Kind.ToString()] = $r.State.ToString() }; "
        "$out | ConvertTo-Json -Compress"
    )
    r = _ps(script)
    try:
        return json.loads(r.stdout.strip() or "{}")
    except Exception:
        return {}


def _set_radio(kind: str, on: bool) -> tuple[bool, str]:
    target_kind = "WiFi" if kind == "wifi" else "Bluetooth"
    target_state = "On" if on else "Off"
    script = (
        _RADIO_PS
        + f"\n$target = $radios | Where-Object {{ $_.Kind -eq '{target_kind}' }} | Select-Object -First 1\n"
        "if (-not $target) { Write-Output 'NO_RADIO'; exit 0 }\n"
        f"Await ($target.SetStateAsync([Windows.Devices.Radios.RadioState]::{target_state})) "
        "([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null\n"
        "Start-Sleep -Milliseconds 300\n"
        "Write-Output $target.State.ToString()"
    )
    r = _ps(script)
    out = (r.stdout or "").strip().splitlines()
    last = out[-1].strip() if out else ""
    if last == "NO_RADIO":
        return False, f"No {target_kind} adapter was found on this PC."
    if last.lower() == target_state.lower():
        return True, f"{target_kind} is now {target_state.upper()}."
    return False, f"Asked Windows to turn {target_kind} {target_state.lower()}, state reported: {last or r.stderr.strip() or 'unknown'}."


@tool("get_wireless_status", "Check current Wi-Fi network (SSID, signal strength) and Bluetooth radio status.")
def get_wireless_status():
    radios = _query_radios()
    wlan = subprocess.run(
        ["netsh", "wlan", "show", "interfaces"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
    )
    info: dict[str, str] = {}
    for line in (wlan.stdout or "").splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            k_clean = k.strip().lower()
            if k_clean in ("state", "ssid", "signal"):
                info.setdefault(k_clean, v.strip())

    wifi_state = info.get("state") or radios.get("WiFi", "unknown")
    ssid = info.get("ssid", "")
    signal = info.get("signal", "")
    bt_state = radios.get("Bluetooth", "not present")
    summary = f"Wi-Fi: {wifi_state}" + (f" ({ssid}, {signal})" if ssid else "") + f"; Bluetooth: {bt_state}."
    return done(summary, {"wifi": wifi_state, "ssid": ssid, "signal": signal, "bluetooth": bt_state})


@tool(
    "enable_wireless",
    "Turn Wi-Fi or Bluetooth ON.",
    params={"radio": {"type": "string", "enum": ["wifi", "bluetooth"]}},
    required=("radio",),
)
def enable_wireless(radio: str):
    rad = radio.strip().lower()
    if rad not in ("wifi", "bluetooth"):
        return ask("Specify 'wifi' or 'bluetooth'.")
    ok, msg = _set_radio(rad, True)
    return done(msg) if ok else unverified(msg)


@tool(
    "disable_wireless",
    "Turn Wi-Fi or Bluetooth OFF (confirms first because turning off Wi-Fi disconnects cloud voice).",
    params={"radio": {"type": "string", "enum": ["wifi", "bluetooth"]}},
    required=("radio",),
    risk=Risk.SENSITIVE,
    confirm=lambda a: (
        "Turn off Wi-Fi? Cloud voice will disconnect until Wi-Fi is back on."
        if str(a.get("radio", "")).lower() == "wifi"
        else "Turn off Bluetooth? Wireless headphones or mice may disconnect."
    ),
)
def disable_wireless(radio: str):
    rad = radio.strip().lower()
    if rad not in ("wifi", "bluetooth"):
        return ask("Specify 'wifi' or 'bluetooth'.")
    ok, msg = _set_radio(rad, False)
    return done(msg) if ok else unverified(msg)


# ═══════════════════════════════════════════════════ Settings deep-links ══
@tool(
    "open_windows_setting",
    "Open a specific Windows Settings page directly: " + ", ".join(SETTINGS_PAGES) + ".",
    params={"page": {"type": "string", "enum": list(SETTINGS_PAGES)}},
    required=("page",),
)
def open_windows_setting(page: str):
    uri = SETTINGS_PAGES.get(page.strip().lower())
    if not uri:
        return ask(f"Unknown settings page '{page}'. Choose from: {', '.join(SETTINGS_PAGES)}.")
    import os

    os.startfile(uri)  # noqa: S606
    for _ in range(16):
        time.sleep(0.25)
        matches = winapi.find_windows("settings")
        if matches:
            winapi.bring_to_front(matches[0].hwnd)
            return done(f"Opened Windows Settings ({page.replace('_', ' ')}).")
    return unverified(f"Requested Windows Settings ({page.replace('_', ' ')}).")


# ═══════════════════════════════════════════════════ Clipboard ════════════
@tool("read_clipboard", "Read whatever text is currently copied on the Windows clipboard.")
def read_clipboard():
    try:
        win32clipboard.OpenClipboard()
        try:
            if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return done("The clipboard doesn't currently hold text.", {"text": ""})
            txt = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) or ""
        finally:
            win32clipboard.CloseClipboard()
    except Exception as e:
        return failed(f"Couldn't read clipboard: {e}")
    snippet = txt[:8000]
    return done(
        f"Read {len(snippet)} characters from the clipboard.",
        {"clipboard": wrap_untrusted(snippet, "clipboard")},
    )


@tool(
    "write_clipboard",
    "Copy text onto the Windows clipboard so the user can paste it anywhere.",
    params={"text": {"type": "string", "description": "Text to copy"}},
    required=("text",),
)
def write_clipboard(text: str):
    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            got = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
    except Exception as e:
        return failed(f"Couldn't write clipboard: {e}")
    if got == text:
        return done(f"Copied {len(text)} characters to the clipboard.")
    return unverified("Sent text to clipboard, but readback differed.")
