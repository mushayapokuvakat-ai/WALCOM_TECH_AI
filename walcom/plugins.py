"""Single-file drop-in Plugin System for WALCOM.

Drop any `.py` file (not starting with `_`) into either:
  * `<project_or_install>/plugins/` (bundled plugins), or
  * `%APPDATA%\\WALCOM\\plugins/` (user-installed plugins)

Plugins register tools with `@plugin_tool(...)` (an alias of `@tool` that tags
ownership and tolerates reloads). A syntax error or crash inside one plugin is
isolated and logged — it never breaks WALCOM or any other plugin.
"""
from __future__ import annotations

import hashlib
import importlib.util
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import paths
from .settings import Settings
from .tools.base import REGISTRY, Result, Risk, Tool

log = logging.getLogger("walcom.plugins")


@dataclass
class PluginInfo:
    name: str
    path: str
    sha256: str
    version: str = "1.0.0"
    description: str = ""
    enabled: bool = True
    tools: list[str] = field(default_factory=list)
    error: str = ""


def user_plugins_dir() -> Path:
    d = paths.data_dir() / "plugins"
    d.mkdir(parents=True, exist_ok=True)
    return d


def bundled_plugins_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent.parent
    d = base / "plugins"
    d.mkdir(parents=True, exist_ok=True)
    return d


_ACTIVE_PLUGIN_TOOLS: list[str] | None = None


def plugin_tool(
    name: str,
    description: str,
    params: dict[str, dict] | None = None,
    required: tuple[str, ...] | list[str] = (),
    risk: Risk = Risk.SAFE,
    confirm: Callable[[dict], str] | None = None,
):
    """Decorator used by plugin `.py` files to expose a voice tool to WALCOM."""

    def wrap(func: Callable[..., Result]) -> Callable[..., Result]:
        REGISTRY[name] = Tool(
            name=name,
            description=description,
            func=func,
            params=params or {},
            required=tuple(required),
            risk=risk,
            confirm=confirm,
        )
        if _ACTIVE_PLUGIN_TOOLS is not None:
            _ACTIVE_PLUGIN_TOOLS.append(name)
        return func

    return wrap


class PluginManager:
    def __init__(self) -> None:
        self._loaded: dict[str, PluginInfo] = {}

    def discover_files(self) -> list[Path]:
        seen_stems: set[str] = set()
        files: list[Path] = []
        for folder in (bundled_plugins_dir(), user_plugins_dir()):
            if not folder.is_dir():
                continue
            for p in sorted(folder.glob("*.py")):
                if p.name.startswith("_"):
                    continue
                if p.stem in seen_stems:
                    continue
                seen_stems.add(p.stem)
                files.append(p)
        return files

    def load_all(self, disabled: list[str] | None = None) -> list[PluginInfo]:
        global _ACTIVE_PLUGIN_TOOLS
        disabled_set = {d.lower().strip() for d in (disabled if disabled is not None else Settings.load().disabled_plugins)}

        results: list[PluginInfo] = []
        for py_file in self.discover_files():
            pname = py_file.stem
            digest = hashlib.sha256(py_file.read_bytes()).hexdigest()[:16]
            # Unregister any prior tools from this plugin before disabling or reloading
            prev = self._loaded.get(pname)
            if prev:
                for old_t in prev.tools:
                    REGISTRY.pop(old_t, None)

            if pname.lower() in disabled_set:
                info = PluginInfo(name=pname, path=str(py_file), sha256=digest, enabled=False)
                self._loaded[pname] = info
                results.append(info)
                continue

            bucket: list[str] = []
            _ACTIVE_PLUGIN_TOOLS = bucket
            try:
                spec = importlib.util.spec_from_file_location(f"walcom_plugin_{pname}", str(py_file))
                if spec is None or spec.loader is None:
                    raise ImportError(f"Could not create module spec for {py_file}")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                info = PluginInfo(
                    name=pname,
                    path=str(py_file),
                    sha256=digest,
                    version=str(getattr(mod, "PLUGIN_VERSION", "1.0.0")),
                    description=str(getattr(mod, "PLUGIN_DESCRIPTION", (mod.__doc__ or "").strip().splitlines()[0] if mod.__doc__ else "")),
                    enabled=True,
                    tools=list(bucket),
                )
            except Exception as e:
                log.warning("Plugin %s failed to load: %s", pname, e)
                for partial_t in bucket:
                    REGISTRY.pop(partial_t, None)
                info = PluginInfo(
                    name=pname,
                    path=str(py_file),
                    sha256=digest,
                    enabled=True,
                    error=str(e),
                )
            finally:
                _ACTIVE_PLUGIN_TOOLS = None

            self._loaded[pname] = info
            results.append(info)
        return results

    def list_plugins(self) -> list[PluginInfo]:
        if not self._loaded:
            return self.load_all()
        return list(self._loaded.values())


PLUGINS = PluginManager()
