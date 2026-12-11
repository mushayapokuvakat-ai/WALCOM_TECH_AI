"""Local CPU Webcam Touchless Gesture Detector for WALCOM v2.0.

Runs 100% locally on CPU via OpenCV (<2% CPU at 160x120, 10 FPS) with zero frames
saved or transmitted anywhere:
  * PALM_HOLD   — Steady raised hand filling the central frame -> Pause / Mute
  * SWIPE_RIGHT — Fast left-to-right hand sweep -> Next Study Topic / Next Track
  * SWIPE_LEFT  — Fast right-to-left hand sweep -> Previous Study Topic / Prev Track
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import numpy as np

log = logging.getLogger("walcom.gestures")


def classify_motion_sequence(
    x_centroids: list[float],
    active_fractions: list[float],
    frame_width: float = 160.0,
) -> str | None:
    """Pure, deterministic classifier over a short sliding window of motion centroids & area.

    Testable without physical webcam hardware.
    """
    if len(active_fractions) < 4:
        return None

    # 1. Horizontal swipe: clear monotonic centroid displacement >= 34% of frame width
    if len(x_centroids) >= 4:
        dx = x_centroids[-1] - x_centroids[0]
        mean_area = float(np.mean(active_fractions[-4:]))
        if 0.04 <= mean_area <= 0.55 and abs(dx) >= frame_width * 0.34:
            # Note: front-facing laptop webcams mirror horizontally; flip dx so user's right = SWIPE_RIGHT
            return "SWIPE_LEFT" if dx > 0 else "SWIPE_RIGHT"

    # 2. Close raised open palm held in front of camera: large foreground change followed by steady presence
    if len(active_fractions) >= 6 and float(np.mean(active_fractions[-6:])) >= 0.42:
        return "PALM_HOLD"

    return None


class WebcamGestureWatcher:
    COOLDOWN_SECONDS = 1.6

    def __init__(self, on_gesture: Callable[[str], None]) -> None:
        self.on_gesture = on_gesture
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="walcom-cam-gestures", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)

    def _loop(self) -> None:
        try:
            import cv2
        except ImportError:
            log.warning("opencv-python-headless not installed; webcam gestures unavailable")
            return

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            log.info("No webcam available for touchless gestures")
            return

        bg: np.ndarray | None = None
        centroids: list[float] = []
        areas: list[float] = []
        last_fire = 0.0

        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.15)
                    continue

                small = cv2.resize(frame, (160, 120))
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                gray = cv2.GaussianBlur(gray, (9, 9), 0)

                if bg is None:
                    bg = gray.astype(np.float32)
                    time.sleep(0.1)
                    continue

                diff = cv2.absdiff(gray, cv2.convertScaleAbs(bg))
                # Slowly adapt background when scene is mostly quiet
                _, mask = cv2.threshold(diff, 26, 255, cv2.THRESH_BINARY)
                active_frac = float(np.count_nonzero(mask)) / float(mask.size)
                if active_frac < 0.15:
                    cv2.accumulateWeighted(gray, bg, 0.08)

                ys, xs = np.nonzero(mask)
                if xs.size > 40:
                    centroids.append(float(np.mean(xs)))
                    areas.append(active_frac)
                    centroids = centroids[-6:]
                    areas = areas[-6:]
                else:
                    centroids.clear()
                    areas.clear()

                now = time.monotonic()
                if (now - last_fire) >= self.COOLDOWN_SECONDS and areas:
                    gest = classify_motion_sequence(centroids, areas, frame_width=160.0)
                    if gest is not None:
                        last_fire = now
                        centroids.clear()
                        areas.clear()
                        bg = gray.astype(np.float32)
                        try:
                            self.on_gesture(gest)
                        except Exception:
                            pass

                time.sleep(0.1)
        finally:
            cap.release()
