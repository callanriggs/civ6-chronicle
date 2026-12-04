"""Build the hash -> name lookup table from a local Civilization VI install.

Civ VI stores most game items (terrain, buildings, great people, moments...)
in save files as 32-bit hashes of their type name. The game writes its full
rules database, including a ``Types`` table of (Type, Hash, Kind), to a cache
folder every time it loads. This script reads that database, plus the English
text shipped with the game (XML files under Base/ and DLC/; the game's own text
cache is incomplete), and writes a compact JSON lookup that ships with the
package, so parsing works on machines without the game installed.

Usage:
    python scripts/build_lookups.py [--cache-dir DIR] [--game-dir DIR] [--out PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_CACHE = Path(os.environ.get("LOCALAPPDATA", "")) / "Firaxis Games" / "Sid Meier's Civilization VI" / "Cache"
DEFAULT_GAME = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Sid Meier's Civilization VI")
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "src" / "civ6chronicle" / "data" / "lookups.json"

# Kinds worth naming in a history book or needed to validate parsing.
KINDS = {
    "KIND_BUILDING",
    "KIND_BELIEF",
    "KIND_CIVIC",
    "KIND_CIVILIZATION",
    "KIND_CONTINENT",
    "KIND_DISTRICT",
    "KIND_ERA",
    "KIND_FEATURE",
    "KIND_GOVERNMENT",
    "KIND_GOVERNOR",
    "KIND_GREAT_PERSON_CLASS",
    "KIND_GREAT_PERSON_INDIVIDUAL",
    "KIND_GREATWORK",
    "KIND_IMPROVEMENT",
    "KIND_LEADER",
    "KIND_MOMENT",
    "KIND_MOMENT_DATA",
    "KIND_NAMED_DESERT",
    "KIND_NAMED_LAKE",
    "KIND_NAMED_MOUNTAIN",
    "KIND_NAMED_RIVER",
    "KIND_NAMED_SEA",
    "KIND_NAMED_VOLCANO",
    "KIND_POLICY",
    "KIND_PROJECT",
    "KIND_RANDOM_EVENT",
    "KIND_RELIGION",
    "KIND_RESOURCE",
    "KIND_ROUTE",
    "KIND_TECH",
    "KIND_TERRAIN",
    "KIND_UNIT",
    "KIND_VICTORY",
}


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def clean(text: str) -> str:
    """Keep the first grammatical form ("King|Kings" -> "King")."""
    return text.split("|")[0].strip()


def read_game_text(game_dir: Path) -> dict[str, str]:
    """English strings from the game's localisation XML (Base + DLC)."""
    text: dict[str, str] = {}
    files = sorted(game_dir.glob("Base/**/*.xml")) + sorted(game_dir.glob("DLC/**/*.xml"))
    for path in files:
        in_english_dir = "en_US" in path.parts
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            continue
        for section in root.iter():
            if section.tag not in ("LocalizedText", "EnglishText", "BaseGameText"):
                continue
            for row in section:
                tag = row.get("Tag")
                lang = row.get("Language")
                if not tag or not (
                    lang == "en_US"
                    or (lang is None and in_english_dir)
                    or (lang is None and section.tag in ("EnglishText", "BaseGameText"))
                ):
                    continue
                node = row.find("Text")
                value = node.text if node is not None else row.get("Text")
                if value:
                    text[tag] = value
    return text


def build(cache_dir: Path, game_dir: Path | None) -> dict:
    gameplay = ro(cache_dir / "DebugGameplay.sqlite")
    loc = ro(cache_dir / "DebugLocalization.sqlite")

    text = dict(loc.execute("SELECT Tag, Text FROM LocalizedText WHERE Language = 'en_US' AND Text IS NOT NULL"))
    if game_dir and game_dir.is_dir():
        text.update(read_game_text(game_dir))

    # Map each type to its display-name tag, from every table that has both a
    # *Type column matching the table name and a Name column (Buildings.BuildingType/Name, ...).
    name_tags: dict[str, str] = {}
    tables = [r[0] for r in gameplay.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for table in tables:
        cols = [r[1] for r in gameplay.execute(f'PRAGMA table_info("{table}")')]
        if "Name" not in cols:
            continue
        type_col = next((c for c in cols if c.endswith("Type") and len(c) > 4 and table.startswith(c[:-4])), None)
        if type_col is None:
            continue
        for type_name, tag in gameplay.execute(f'SELECT "{type_col}", Name FROM "{table}"'):
            if isinstance(type_name, str) and isinstance(tag, str):
                name_tags.setdefault(type_name, tag)

    types: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    for type_name, hash_, kind in gameplay.execute("SELECT Type, Hash, Kind FROM Types"):
        if kind not in KINDS:
            continue
        types[str(hash_ & 0xFFFFFFFF)] = [type_name, kind]
        for tag in (name_tags.get(type_name), f"LOC_{type_name}_NAME", f"LOC_{type_name}"):
            if tag and tag in text:
                names[type_name] = clean(text[tag])
                break

    # Moment sentence templates, e.g. "{1_CivName} founded {2_ReligionName}." Used in later phases.
    moment_templates = {}
    for moment, tag in gameplay.execute("SELECT MomentType, InstanceDescription FROM Moments"):
        if tag in text:
            moment_templates[moment] = text[tag]
    # How much the game itself values each moment: era score (0-5) and interest level (0-3).
    moment_scores = {
        moment: [era_score or 0, interest or 0]
        for moment, era_score, interest in gameplay.execute("SELECT MomentType, EraScore, InterestLevel FROM Moments")
    }

    city_names = {tag: clean(t) for tag, t in text.items() if tag.startswith("LOC_CITY_NAME_")}
    map_sizes = {m: [w, h] for m, w, h in gameplay.execute("SELECT MapSizeType, GridWidth, GridHeight FROM Maps")}

    return {
        "_about": "Generated by scripts/build_lookups.py from a local Civ VI install. Game data (c) Firaxis Games.",
        "types": dict(sorted(types.items(), key=lambda kv: int(kv[0]))),
        "names": dict(sorted(names.items())),
        "moment_templates": dict(sorted(moment_templates.items())),
        "moment_scores": dict(sorted(moment_scores.items())),
        "city_names": dict(sorted(city_names.items())),
        "map_sizes": map_sizes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    data = build(args.cache_dir, args.game_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(
        f"Wrote {args.out} ({args.out.stat().st_size // 1024} KiB): {len(data['types'])} types, "
        f"{len(data['names'])} names, {len(data['moment_templates'])} moment templates, "
        f"{len(data['city_names'])} city names"
    )


if __name__ == "__main__":
    main()
