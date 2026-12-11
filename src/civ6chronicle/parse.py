"""Parse one ``.Civ6Save`` into a :class:`SaveSnapshot`.

Each section is read independently: if one fails (game patch, mod, unusual
map) the rest still parse, and the failure is recorded in ``warnings``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from .lookups import Lookups, default_lookups
from .model import GameInfo, SaveSnapshot
from .save import container as c
from .save.cities import read_cities
from .save.container import SaveContainer
from .save.diplomacy import read_diplomacy, read_wars
from .save.moments import check_subjects, read_moments
from .save.players import current_turn, read_players, read_turn_table
from .save.summary import read_stats
from .save.tiles import TileReader

T = TypeVar("T")
AUTOSAVE_RE = re.compile(r"AutoSave_(\d+)", re.IGNORECASE)


def parse_save(path: str | Path, *, lookups: Lookups | None = None, include_tiles: bool = True) -> SaveSnapshot:
    lookups = lookups or default_lookups()
    path = Path(path)
    save = SaveContainer.load(path)
    warnings: list[str] = []

    def attempt(section: str, fn: Callable[[], T], default: T) -> T:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - one bad section must not sink the rest
            warnings.append(f"{section}: {type(exc).__name__}: {exc}")
            return default

    turn = current_turn(read_turn_table(save.body))
    match = AUTOSAVE_RE.search(path.stem)
    if match and int(match.group(1)) != turn:
        warnings.append(f"file name says turn {int(match.group(1))} but the save says turn {turn}")

    map_size_type = save.header_string(c.KEY_MAP_SIZE)
    game = GameInfo(
        turn=turn,
        game_speed=save.header_string(c.KEY_GAME_SPEED),
        map_size=map_size_type,
        map_script=attempt("map script", lambda: save.header_localized(c.KEY_MAP_SCRIPT), None),
        difficulty=save.header_string(c.KEY_DIFFICULTY),
        game_version=save.header_string(c.KEY_GAME_VERSION),
        save_name=save.header_utf16(c.KEY_SAVE_NAME),
        local_leader=save.header_string(c.KEY_LOCAL_LEADER),
    )

    players = attempt("players", lambda: read_players(save, lookups), [])
    if turn == 1 and not players:
        warnings.append("players: unknown before the first turn is played (turn 1 save)")

    tile_reader = TileReader(lookups)
    map_data = attempt("map", lambda: tile_reader.read(save.body, lookups.map_sizes.get(map_size_type or "")), None)
    if tile_reader.warnings:
        shown = tile_reader.warnings[:5]
        more = len(tile_reader.warnings) - len(shown)
        warnings.extend(f"map: {w}" for w in shown)
        if more:
            warnings.append(f"map: ... and {more} more tile warnings")

    cities = attempt("cities", lambda: read_cities(save.body, lookups, map_data), [])
    slots = {p.slot for p in players} or None
    diplomacy = attempt("diplomacy", lambda: read_diplomacy(save.body, slots), [])
    wars = attempt("wars", lambda: read_wars(save.body, turn), [])
    stats = attempt("stats", lambda: read_stats(save.body, turn), [])
    size = (map_data.width, map_data.height) if map_data else (0, 0)
    moments = attempt("moments", lambda: read_moments(save.body, lookups, turn, size), [])
    problem = check_subjects(moments, lookups)
    if problem:
        warnings.append(
            f"moments: {problem}, so the lookups were built for other game rules; wonder, great person and "
            "religion names are left out. Load this game, then rerun scripts/build_lookups.py."
        )
        moments = [m.model_copy(update={"subjects": {}}) for m in moments]

    if map_data:
        tiles = Counter(t.owner for t in map_data.tiles if t.owner is not None)
        # One live city per location: its latest register record, still owned by that record's owner.
        latest = {c.location: c for c in sorted(cities, key=lambda c: c.register_index or 0)}
        held = Counter(c.owner for c in latest.values() if c.tile_owner == c.owner)
        players = [
            p.model_copy(
                update={
                    "tiles_owned": tiles[p.slot],
                    "cities_owned": held[p.slot],
                    "alive": tiles[p.slot] > 0 or held[p.slot] > 0,
                }
            )
            for p in players
        ]

    if map_data and not include_tiles:
        map_data = map_data.model_copy(update={"tiles": []})

    return SaveSnapshot(
        source_file=path.name,
        game=game,
        players=players,
        map=map_data,
        cities=cities,
        diplomacy=diplomacy,
        wars=wars,
        stats=stats,
        moments=moments,
        warnings=warnings,
    )
