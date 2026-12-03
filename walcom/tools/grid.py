"""Voice Mouse Grid state & tools (cells 1..36, with sub-cell zoom).

Works anywhere — even on custom-drawn canvases, games, remote desktops, or
legacy apps that expose zero UI Automation controls.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from . import winapi
from .base import ask, done, tool

COLS = 6
ROWS = 6
TOTAL_CELLS = COLS * ROWS  # 1..36


@dataclass
class GridRect:
    left: int
    top: int
    width: int
    height: int

    def cell_rect(self, cell: int) -> "GridRect":
        if not (1 <= cell <= TOTAL_CELLS):
            raise ValueError(f"Cell must be between 1 and {TOTAL_CELLS}")
        idx = cell - 1
        r, c = divmod(idx, COLS)
        cw = self.width / COLS
        ch = self.height / ROWS
        return GridRect(
            left=round(self.left + c * cw),
            top=round(self.top + r * ch),
            width=max(1, round(cw)),
            height=max(1, round(ch)),
        )

    def cell_center(self, cell: int) -> tuple[int, int]:
        sub = self.cell_rect(cell)
        return sub.left + sub.width // 2, sub.top + sub.height // 2


class GridManager:
    def __init__(self) -> None:
        self.visible: bool = False
        self.bounds: GridRect = GridRect(0, 0, 1920, 1080)
        self._listener: Callable[[bool, GridRect], None] | None = None

    def set_listener(self, fn: Callable[[bool, GridRect], None] | None) -> None:
        self._listener = fn

    def _notify(self) -> None:
        if self._listener:
            try:
                self._listener(self.visible, self.bounds)
            except Exception:
                pass

    def show_full(self) -> GridRect:
        w, h = winapi.screen_size()
        self.bounds = GridRect(0, 0, max(1, w), max(1, h))
        self.visible = True
        self._notify()
        return self.bounds

    def zoom(self, cell: int) -> GridRect:
        if not self.visible:
            self.show_full()
        self.bounds = self.bounds.cell_rect(cell)
        self.visible = True
        self._notify()
        return self.bounds

    def hide(self) -> None:
        self.visible = False
        self._notify()


GRID = GridManager()


@tool(
    "show_mouse_grid",
    "Overlay a numbered 6x6 grid (cells 1 to 36) across the screen so the user can click or zoom any spot by number.",
)
def show_mouse_grid():
    rect = GRID.show_full()
    return done(
        "Mouse grid (1–36) is on screen. Say a number to click or 'zoom' plus a number for precision.",
        {"width": rect.width, "height": rect.height, "cells": TOTAL_CELLS},
    )


@tool(
    "zoom_mouse_grid",
    "Zoom the numbered mouse grid into one cell (1–36) for pinpoint clicking on small targets.",
    params={"cell": {"type": "integer", "description": "Cell number 1–36"}},
    required=("cell",),
)
def zoom_mouse_grid(cell: int):
    if not (1 <= int(cell) <= TOTAL_CELLS):
        return ask(f"Pick a grid number between 1 and {TOTAL_CELLS}.")
    rect = GRID.zoom(int(cell))
    return done(
        f"Zoomed grid into cell {cell}. Pick 1–36 inside it to click.",
        {"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height},
    )


@tool(
    "click_mouse_grid",
    "Click (or double-click, right-click, or move to) a numbered cell (1–36) on the mouse grid, then hide the grid.",
    params={
        "cell": {"type": "integer", "description": "Cell number 1–36"},
        "action": {
            "type": "string",
            "enum": ["left_click", "double_click", "right_click", "move_only"],
            "description": "Default left_click",
        },
        "keep_open": {"type": "boolean", "description": "Keep grid visible after action (default false)"},
    },
    required=("cell",),
)
def click_mouse_grid(cell: int, action: str = "left_click", keep_open: bool = False):
    c = int(cell)
    if not (1 <= c <= TOTAL_CELLS):
        return ask(f"Grid cell must be between 1 and {TOTAL_CELLS}.")
    if not GRID.visible:
        GRID.show_full()
    cx, cy = GRID.bounds.cell_center(c)
    if not keep_open:
        GRID.hide()
        time.sleep(0.05)

    act = (action or "left_click").lower()
    if act == "move_only":
        gx, gy = winapi.move_mouse(cx, cy)
        return done(f"Moved cursor to grid cell {c} ({gx}, {gy}).", {"x": gx, "y": gy})
    btn = "right" if act == "right_click" else "left"
    dbl = act == "double_click"
    gx, gy = winapi.mouse_click(btn, x=cx, y=cy, double=dbl)
    return done(f"{act.replace('_', ' ').capitalize()} on grid cell {c} ({gx}, {gy}).", {"x": gx, "y": gy})


@tool("hide_mouse_grid", "Hide the numbered mouse grid overlay.")
def hide_mouse_grid():
    GRID.hide()
    return done("Mouse grid hidden.")
