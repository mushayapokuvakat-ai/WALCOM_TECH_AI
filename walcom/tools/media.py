"""Volume, mute, brightness and media playback."""
from __future__ import annotations

import subprocess
import time
from ctypes import POINTER, cast

from . import winapi
from .base import ask, done, failed, tool, unverified

CREATE_NO_WINDOW = 0x08000000


# ═══════════════════════════════════════════════════════════════ volume ══
def _endpoint():
    """IAudioEndpointVolume of the default speakers (COM; initialised per thread)."""
    import comtypes
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    dev = AudioUtilities.GetSpeakers()
    ep = getattr(dev, "EndpointVolume", None)       # newer pycaw wraps the device
    if ep is not None:
        return ep
    iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def get_volume() -> tuple[int, bool]:
    ep = _endpoint()
    return round(ep.GetMasterVolumeLevelScalar() * 100), bool(ep.GetMute())


def _set_volume(level: int) -> tuple[int, bool]:
    ep = _endpoint()
    level = max(0, min(100, int(level)))
    ep.SetMasterVolumeLevelScalar(level / 100.0, None)
    if level > 0 and ep.GetMute():
        ep.SetMute(0, None)       # like the volume keys: turning it up unmutes
    time.sleep(0.05)
    return get_volume()


@tool("set_volume",
      "Set the speaker volume to an exact level 0-100. Use for 'volume 40', 'set volume to half'.",
      params={"level": {"type": "integer", "description": "0-100"}}, required=("level",))
def set_volume(level: int):
    try:
        got, muted = _set_volume(level)
    except Exception as e:
        return failed(f"Couldn't reach the audio device: {e}")
    if abs(got - max(0, min(100, level))) <= 1:
        return done(f"Volume is now {got}%" + (" (muted)" if muted else "") + ".")
    return unverified(f"Asked for {level}%, the device reports {got}%.")


@tool("change_volume",
      "Turn the volume up or down BY an amount (positive = up, negative = down). "
      "'a bit louder' = +10, 'much quieter' = -25. For an exact level use set_volume.",
      params={"amount": {"type": "integer", "description": "Percentage points, e.g. 10 or -20"}},
      required=("amount",))
def change_volume(amount: int):
    try:
        cur, _ = get_volume()
        got, muted = _set_volume(cur + int(amount))
    except Exception as e:
        return failed(f"Couldn't reach the audio device: {e}")
    return done(f"Volume {cur}% → {got}%" + (" (muted)" if muted else "") + ".")


@tool("mute",
      "Mute, unmute or toggle the speakers.",
      params={"state": {"type": "string", "enum": ["mute", "unmute", "toggle"]}}, required=("state",))
def mute(state: str):
    try:
        ep = _endpoint()
        cur = bool(ep.GetMute())
        want = {"mute": True, "unmute": False}.get(state.lower(), not cur)
        ep.SetMute(1 if want else 0, None)
        time.sleep(0.05)
        now = bool(ep.GetMute())
    except Exception as e:
        return failed(f"Couldn't reach the audio device: {e}")
    if now == want:
        return done("Muted." if now else "Unmuted.")
    return unverified("Mute state didn't change.")


@tool("get_volume", "Read the current volume level and mute state.")
def get_volume_tool():
    try:
        lvl, muted = get_volume()
    except Exception as e:
        return failed(f"Couldn't reach the audio device: {e}")
    return done(f"Volume is {lvl}%" + (", muted" if muted else "") + ".", {"level": lvl, "muted": muted})


# ═══════════════════════════════════════════════════════════ brightness ══
def _ps(cmd: str, timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                          capture_output=True, text=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)


def _get_brightness() -> int | None:
    r = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
            "-ErrorAction Stop | Select-Object -First 1).CurrentBrightness")
    try:
        return int(r.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def _set_brightness(level: int) -> int | None:
    level = max(0, min(100, int(level)))
    _ps("$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop; "
        f"$m | ForEach-Object {{ Invoke-CimMethod -InputObject $_ -MethodName WmiSetBrightness "
        f"-Arguments @{{Timeout=0; Brightness=[byte]{level}}} | Out-Null }}")
    time.sleep(0.3)
    return _get_brightness()


_NO_BRIGHTNESS = ("This screen doesn't let Windows change its brightness by software — usually an "
                  "external monitor. Use the monitor's own buttons.")


@tool("set_brightness", "Set screen brightness to an exact level 0-100 (laptop/built-in screens).",
      params={"level": {"type": "integer", "description": "0-100"}}, required=("level",))
def set_brightness(level: int):
    if _get_brightness() is None:
        return failed(_NO_BRIGHTNESS)
    got = _set_brightness(level)
    if got is not None and abs(got - level) <= 5:
        return done(f"Brightness is now {got}%.")
    return unverified(f"Asked for {level}% brightness; screen reports {got}%.")


@tool("change_brightness", "Make the screen brighter or dimmer BY an amount (positive = brighter).",
      params={"amount": {"type": "integer", "description": "Percentage points, e.g. 10 or -20"}},
      required=("amount",))
def change_brightness(amount: int):
    cur = _get_brightness()
    if cur is None:
        return failed(_NO_BRIGHTNESS)
    got = _set_brightness(cur + int(amount))
    return done(f"Brightness {cur}% → {got}%.") if got is not None else unverified("Brightness change sent.")


# ═══════════════════════════════════════════════════════════════ media ══
_MEDIA = {"play_pause": 0xB3, "play": 0xB3, "pause": 0xB3, "next": 0xB0,
          "previous": 0xB1, "stop": 0xB2}


@tool("media_control",
      "Control whatever music/video is playing (Spotify, YouTube in a browser, etc.) using the "
      "system media keys: play_pause, next, previous, stop.",
      params={"action": {"type": "string", "enum": ["play_pause", "next", "previous", "stop"]}},
      required=("action",))
def media_control(action: str):
    vk = _MEDIA.get(action.lower())
    if vk is None:
        return ask(f"Unknown media action '{action}'.")
    winapi.press_combo([vk])
    return unverified(f"Sent the {action.replace('_', '/')} media key. Players don't report back, "
                      "so I can't confirm it.")
