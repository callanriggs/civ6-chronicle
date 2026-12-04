"""Phase 5: render the written book as one self-contained, illustrated HTML page."""

from __future__ import annotations

import re
from pathlib import Path

from ..model import SaveSnapshot
from ..parse import parse_save
from ..story.model import Chapter
from .page import render_book

__all__ = ["map_saves", "render_book"]

AUTOSAVE_RE = re.compile(r"AutoSave_(\d+)", re.IGNORECASE)


def map_saves(saves_dir: Path, chapters: list[Chapter], paths: list[Path] | None = None) -> dict[int, Path]:
    """For each chapter, the save showing the world at the end of its era.

    A save made at the start of turn N shows the world after turn N-1, so the
    ideal save for an era ending on turn E is turn E+1. Otherwise the latest
    earlier save inside the era is used; a chapter with none gets no map.
    """
    by_turn: dict[int, Path] = {}
    for path in paths if paths is not None else saves_dir.glob("*.Civ6Save"):
        m = AUTOSAVE_RE.search(path.stem)
        if m:
            by_turn[int(m.group(1))] = path
    picked = {}
    for ch in chapters:
        candidates = [t for t in by_turn if ch.turn_start < t <= ch.turn_end + 1]
        if candidates:
            picked[ch.number] = by_turn[max(candidates)]
    return picked


def load_maps(saves_dir: Path | None, chapters: list[Chapter]) -> dict[int, SaveSnapshot]:
    if saves_dir is None:
        return {}
    return {n: parse_save(path) for n, path in map_saves(saves_dir, chapters).items()}
