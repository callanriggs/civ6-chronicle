"""Build the hash -> name lookup table from a local Civilization VI install.

Civ VI stores most game items (terrain, buildings, great people, moments...)
in save files as 32-bit hashes of their type name. The game writes its full
rules database, including a ``Types`` table of (Type, Hash, Kind), to a cache
folder every time it loads. This script reads that database, plus the English
text shipped with the game (XML files under Base/ and DLC/; the game's own text
cache is incomplete), and writes a compact JSON lookup that ships with the
package, so parsing works on machines without the game installed.

The cache only holds the rules of the game loaded last (its DLC and game
mode), so by default the hash and name tables are merged with the existing
lookup file: hashes never change, and nothing is lost by building from a game
with less content. The ``rows`` tables are different: some save fields store a
row number rather than a hash, and row numbers depend on that game's rules. So
load the game you want a book of (a save of it is enough) before running this.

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

# Moment parameters that hold a row number in one of these tables, not a hash.
# The row number is the row's position in the table (by rowid), which is the game's
# own Index for that ruleset.
ROW_TABLES = {
    "BELIEF": ("Beliefs", "BeliefType"),
    "BUILDING": ("Buildings", "BuildingType"),
    "CIVIC": ("Civics", "CivicType"),
    "CONTINENT": ("Continents", "ContinentType"),
    "DISTRICT": ("Districts", "DistrictType"),
    "FEATURE": ("Features", "FeatureType"),
    "GOVERNMENT": ("Governments", "GovernmentType"),
    "GOVERNOR": ("Governors", "GovernorType"),
    "GREAT_PERSON_INDIVIDUAL": ("GreatPersonIndividuals", "GreatPersonIndividualType"),
    "GREAT_WORK": ("GreatWorks", "GreatWorkType"),
    "IMPROVEMENT": ("Improvements", "ImprovementType"),
    "PROJECT": ("Projects", "ProjectType"),
    "RELIGION": ("Religions", "ReligionType"),
    "RESOURCE": ("Resources", "ResourceType"),
    "TECHNOLOGY": ("Technologies", "TechnologyType"),
    "UNIT": ("Units", "UnitType"),
}


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def clean(text: str) -> str:
    """Keep the first grammatical form ("King|Kings" -> "King")."""
    return text.split("|")[0].strip()


def read_game_text(game_dir: Path) -> dict[str, str]:
    """English strings from the game's localisation XML (Base + DLC).

    Scenario folders are skipped: they rename things for that scenario only (the
    Black Death scenario calls Monarchy "Catholic Monarchy").
    """
    text: dict[str, str] = {}
    files = sorted(game_dir.glob("Base/**/*.xml")) + sorted(game_dir.glob("DLC/**/*.xml"))
    for path in files:
        if any("scenario" in part.lower() for part in path.relative_to(game_dir).parts):
            continue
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


def build(cache_dir: Path, game_dir: Path | None, known_types: dict[str, list[str]] | None = None) -> dict:
    """Lookups from the cache; ``known_types`` (hash -> [type, kind]) are kept and named too."""
    gameplay = ro(cache_dir / "DebugGameplay.sqlite")
    loc = ro(cache_dir / "DebugLocalization.sqlite")

    text = dict(loc.execute("SELECT Tag, Text FROM LocalizedText WHERE Language = 'en_US' AND Text IS NOT NULL"))
    if game_dir and game_dir.is_dir():
        # The game's own text cache wins; the shipped XML only fills what it lacks.
        text = {**read_game_text(game_dir), **text}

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
    rows_of_types = [(t, h & 0xFFFFFFFF, k) for t, h, k in gameplay.execute("SELECT Type, Hash, Kind FROM Types")]
    current = {str(h) for _, h, _ in rows_of_types}
    rows_of_types += [(t, int(h), k) for h, (t, k) in (known_types or {}).items() if h not in current]
    for type_name, hash_, kind in rows_of_types:
        if kind not in KINDS:
            continue
        types[str(hash_)] = [type_name, kind]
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

    rows = {
        key: [r[0] for r in gameplay.execute(f'SELECT "{col}" FROM "{table}" ORDER BY rowid')]
        for key, (table, col) in ROW_TABLES.items()
    }
    great_person_classes = dict(
        gameplay.execute("SELECT GreatPersonIndividualType, GreatPersonClassType FROM GreatPersonIndividuals")
    )

    wonders = sorted(r[0] for r in gameplay.execute("SELECT BuildingType FROM Buildings WHERE IsWonder"))
    natural_wonders = sorted(r[0] for r in gameplay.execute("SELECT FeatureType FROM Features WHERE NaturalWonder"))

    return {
        "_about": "Generated by scripts/build_lookups.py from a local Civ VI install. Game data (c) Firaxis Games.",
        "types": dict(sorted(types.items(), key=lambda kv: int(kv[0]))),
        "names": dict(sorted(names.items())),
        "moment_templates": dict(sorted(moment_templates.items())),
        "moment_scores": dict(sorted(moment_scores.items())),
        "city_names": dict(sorted(city_names.items())),
        "map_sizes": map_sizes,
        "rows": rows,
        "great_person_classes": dict(sorted(great_person_classes.items())),
        "wonders": wonders,
        "natural_wonders": natural_wonders,
    }


def merge(old: dict, new: dict) -> dict:
    """Keep every type and name from ``old``; ``new`` wins where both have one."""
    merged = dict(new)
    # Every known type was named again from the current text; an old name is kept only
    # where that found none (content outside the rules loaded last).
    merged["names"] = dict(sorted({**old.get("names", {}), **new.get("names", {})}.items()))
    for key in ("types", "moment_templates", "moment_scores", "city_names", "great_person_classes"):
        both = {**old.get(key, {}), **new.get(key, {})}
        merged[key] = dict(sorted(both.items(), key=lambda kv: int(kv[0]) if key == "types" else kv[0]))
    for key in ("wonders", "natural_wonders"):
        merged[key] = sorted(set(old.get(key, [])) | set(new.get(key, [])))
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--game-dir", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--fresh", action="store_true", help="Don't merge with the existing lookup file.")
    args = parser.parse_args()

    old = json.loads(args.out.read_text(encoding="utf-8")) if not args.fresh and args.out.is_file() else {}
    data = build(args.cache_dir, args.game_dir, old.get("types"))
    if old:
        data = merge(old, data)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(
        f"Wrote {args.out} ({args.out.stat().st_size // 1024} KiB): {len(data['types'])} types, "
        f"{len(data['names'])} names, {len(data['moment_templates'])} moment templates, "
        f"{len(data['city_names'])} city names"
    )


if __name__ == "__main__":
    main()
