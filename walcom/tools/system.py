"""Time, system status, lock, sleep, restart and shutdown."""
from __future__ import annotations

import ctypes
import datetime as _dt
import subprocess

import psutil

from .base import Risk, done, failed, tool, unverified

CREATE_NO_WINDOW = 0x08000000


@tool("get_datetime", "Current local date, time and day of week.")
def get_datetime():
    now = _dt.datetime.now().astimezone()
    return done(now.strftime("It is %A %d %B %Y, %H:%M."), {
        "iso": now.isoformat(timespec="seconds"), "timezone": str(now.tzinfo)})


@tool("system_status", "Battery level, charging state, CPU and memory use, uptime.")
def system_status():
    data: dict = {"cpu_percent": psutil.cpu_percent(interval=0.4),
                  "memory_percent": psutil.virtual_memory().percent}
    bat = psutil.sensors_battery()
    if bat:
        data["battery_percent"] = round(bat.percent)
        data["plugged_in"] = bool(bat.power_plugged)
        if not bat.power_plugged and bat.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN):
            data["battery_minutes_left"] = int(bat.secsleft // 60)
    up = _dt.datetime.now() - _dt.datetime.fromtimestamp(psutil.boot_time())
    data["uptime_hours"] = round(up.total_seconds() / 3600, 1)
    parts = [f"CPU {data['cpu_percent']:.0f}%", f"memory {data['memory_percent']:.0f}%"]
    if bat:
        parts.append(f"battery {data['battery_percent']}% ({'charging' if bat.power_plugged else 'on battery'})")
    return done(", ".join(parts) + ".", data)


@tool("lock_pc", "Lock the computer (back to the sign-in screen). Nothing is closed.")
def lock_pc():
    ok = ctypes.windll.user32.LockWorkStation()
    return done("Locked the PC.") if ok else failed("Windows refused to lock.")


@tool("sleep_pc", "Put the computer to sleep.", risk=Risk.SENSITIVE,
      confirm=lambda a: "Put the computer to sleep now?")
def sleep_pc():
    # SetSuspendState(hibernate=False, force=False, disableWakeEvents=False)
    ok = ctypes.windll.powrprof.SetSuspendState(False, False, False)
    return done("Going to sleep.") if ok else failed("Windows refused to sleep (it may be disabled).")


def _shutdown(args: list[str], what: str):
    r = subprocess.run(["shutdown", *args], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    if r.returncode == 0:
        return done(what)
    return failed((r.stderr or r.stdout or "shutdown command failed").strip())


@tool("shutdown_pc",
      "Shut the computer down after a delay (default 60 s) so it can still be cancelled with cancel_shutdown.",
      params={"delay_seconds": {"type": "integer", "description": "Default 60"}},
      risk=Risk.CRITICAL,
      confirm=lambda a: f"Shut down the computer in {int(a.get('delay_seconds') or 60)} seconds? Unsaved work may be lost.")
def shutdown_pc(delay_seconds: int = 60):
    d = max(0, min(int(delay_seconds or 60), 3600))
    return _shutdown(["/s", "/t", str(d)], f"Shutting down in {d} seconds. Say 'cancel shutdown' to stop it.")


@tool("restart_pc",
      "Restart the computer after a delay (default 60 s); can be cancelled with cancel_shutdown.",
      params={"delay_seconds": {"type": "integer", "description": "Default 60"}},
      risk=Risk.CRITICAL,
      confirm=lambda a: f"Restart the computer in {int(a.get('delay_seconds') or 60)} seconds? Unsaved work may be lost.")
def restart_pc(delay_seconds: int = 60):
    d = max(0, min(int(delay_seconds or 60), 3600))
    return _shutdown(["/r", "/t", str(d)], f"Restarting in {d} seconds. Say 'cancel shutdown' to stop it.")


@tool("sign_out", "Sign the current user out of Windows (closes all apps).", risk=Risk.CRITICAL,
      confirm=lambda a: "Sign out of Windows now? All apps will close.")
def sign_out():
    return _shutdown(["/l"], "Signing out.")


@tool("cancel_shutdown", "Cancel a pending shutdown or restart.")
def cancel_shutdown():
    r = subprocess.run(["shutdown", "/a"], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    if r.returncode == 0:
        return done("Cancelled the pending shutdown/restart.")
    return unverified("There was no shutdown pending, or it couldn't be cancelled.")
