"""Hash -> type name -> English name lookups.

Civ VI stores game items as 32-bit hashes of their type name (``TERRAIN_GRASS``,
``BUILDING_PYRAMIDS``...). ``data/lookups.json`` is generated from a local game
install by ``scripts/build_lookups.py``.
"""

from __future__ import annotations

import json
from functools import cache
from importlib import resources


class Lookups:
    def __init__(self, data: dict) -> None:
        self._types: dict[int, tuple[str, str]] = {int(h): (t, k) for h, (t, k) in data["types"].items()}
        self._hash_of: dict[str, int] = {t: h for h, (t, _) in self._types.items()}
        self._names: dict[str, str] = data["names"]
        self.city_names: dict[str, str] = data.get("city_names", {})
        self.moment_templates: dict[str, str] = data.get("moment_templates", {})
        # moment type -> (era score 0-5, interest level 0-3), as the game rates it
        self.moment_scores: dict[str, tuple[int, int]] = {
            k: (e, i) for k, (e, i) in data.get("moment_scores", {}).items()
        }
        self.map_sizes: dict[str, tuple[int, int]] = {k: (w, h) for k, (w, h) in data.get("map_sizes", {}).items()}
        # Tables whose rows some save fields refer to by position (e.g. "BUILDING" -> building types).
        self.rows: dict[str, list[str]] = data.get("rows", {})
        self.great_person_classes: dict[str, str] = data.get("great_person_classes", {})
        self.wonders: set[str] = set(data.get("wonders", []))
        self.natural_wonders: set[str] = set(data.get("natural_wonders", []))

    def row_type(self, table: str, index: int) -> str | None:
        """Type at a row position, e.g. ``row_type("BUILDING", 50)`` -> ``BUILDING_PYRAMIDS``."""
        rows = self.rows.get(table)
        return rows[index] if rows and 0 <= index < len(rows) else None

    def type_of(self, hash_: int) -> str | None:
        """Type name for a hash (signed or unsigned), e.g. ``TERRAIN_GRASS``."""
        entry = self._types.get(hash_ & 0xFFFFFFFF)
        return entry[0] if entry else None

    def kind_of(self, hash_: int) -> str | None:
        entry = self._types.get(hash_ & 0xFFFFFFFF)
        return entry[1] if entry else None

    def hash_of(self, type_name: str) -> int | None:
        return self._hash_of.get(type_name)

    def hashes_of_kind(self, kind: str) -> set[int]:
        return {h for h, (_, k) in self._types.items() if k == kind}

    def name(self, type_name: str | None) -> str | None:
        """English display name; falls back to a tidied type name."""
        if type_name is None:
            return None
        if type_name in self._names:
            return self._names[type_name]
        return humanize(type_name)

    def city_name(self, tag: str) -> str:
        """``LOC_CITY_NAME_KYOTO`` -> ``Kyoto``. Custom (player-typed) names pass through."""
        if tag in self.city_names:
            return self.city_names[tag]
        if tag.startswith("LOC_CITY_NAME_"):
            return humanize(tag[len("LOC_CITY_NAME_") :])
        if tag.startswith("LOC_CITY_"):
            return humanize(tag[len("LOC_CITY_") :])
        return tag


_PREFIXES = (
    "CIVILIZATION_",
    "LEADER_MINOR_CIV_",
    "LEADER_",
    "BUILDING_",
    "DISTRICT_",
    "IMPROVEMENT_",
    "FEATURE_",
    "TERRAIN_",
    "RESOURCE_",
    "GREAT_PERSON_INDIVIDUAL_",
    "RELIGION_",
    "MOMENT_",
    "ERA_",
    "UNIT_",
    "TECH_",
    "CIVIC_",
    "CONTINENT_",
)


def humanize(type_name: str) -> str:
    """``CIVILIZATION_HONG_KONG`` -> ``Hong Kong``."""
    for prefix in _PREFIXES:
        if type_name.startswith(prefix):
            type_name = type_name[len(prefix) :]
            break
    return " ".join(w.capitalize() for w in type_name.split("_") if w)


@cache
def default_lookups() -> Lookups:
    text = resources.files("civ6chronicle").joinpath("data/lookups.json").read_text(encoding="utf-8")
    return Lookups(json.loads(text))
