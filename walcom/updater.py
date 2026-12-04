"""Semantic version Release Update Checker & SHA-256 installer verifier."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import __version__


def parse_semver(ver: str) -> tuple[int, int, int]:
    nums = [int(x) for x in re.findall(r"\d+", ver.strip().lstrip("vV"))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return nums[0], nums[1], nums[2]


def is_newer_version(candidate: str, current: str = __version__) -> bool:
    return parse_semver(candidate) > parse_semver(current)


def verify_sha256(file_path: Path, expected_hex: str) -> bool:
    clean_expected = expected_hex.strip().lower()
    if len(clean_expected) != 64:
        return False
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower() == clean_expected


@dataclass
class UpdateInfo:
    available: bool
    latest_version: str
    release_url: str = ""
    notes: str = ""


def check_github_release(repo: str, current_version: str = __version__) -> UpdateInfo:
    """Check `https://api.github.com/repos/<owner>/<repo>/releases/latest`."""
    clean_repo = repo.strip().strip("/")
    if "/" not in clean_repo:
        return UpdateInfo(False, current_version)
    url = f"https://api.github.com/repos/{clean_repo}/releases/latest"
    with httpx.Client(timeout=6.0, headers={"Accept": "application/vnd.github+json"}) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return UpdateInfo(False, current_version)
    newer = is_newer_version(tag, current_version)
    return UpdateInfo(
        available=newer,
        latest_version=tag.lstrip("vV"),
        release_url=str(data.get("html_url") or ""),
        notes=str(data.get("body") or "")[:500],
    )
