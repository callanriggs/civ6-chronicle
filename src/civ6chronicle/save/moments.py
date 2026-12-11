"""Historic moments: the game's own timeline (Rise & Fall / Gathering Storm).

Each moment record ends with a fixed block that starts with the moment type's
hash::

    [u32 moment type hash][i32 turn][i32 x][i32 y][i32 player][i32 id][u32 era?]

``x``/``y`` are -9999 when the moment has no map location. Then come one
unknown byte, a u32 parameter count and that many ``[u32 key hash][i32 value]``
pairs. The keys are ``MOMENT_DATA_*`` types (``MOMENT_DATA_BUILDING``,
``MOMENT_DATA_GREAT_PERSON_INDIVIDUAL``...). Most values are row numbers in the
game's rules database: the position of the row in that table, for the rules the
game was played with (``BUILDING`` 50 is the Pyramids in the base game). Player
parameters hold a player slot. After the parameters, a ``LOC_CITY_NAME_*``
string often names the moment's city.

Row numbers depend on the game's DLC and mode, so they are only trusted when
they make sense: every wonder moment must decode to a wonder, every religion
founder to a Great Prophet and every natural-wonder moment to a natural wonder.
If any does not, the lookups were built for different rules and no parameter
of that save is decoded.

Discovered for this project; not documented in Civ6EGRM.
"""

from __future__ import annotations

import re
import struct

from ..lookups import Lookups
from ..model import Moment
from .binary import pack_u32

NO_LOCATION = -9999
TAIL = struct.Struct("<iiiiiI")
CITY_RE = re.compile(rb"LOC_CITY_NAME_[A-Z0-9_]+")
PARAM_WINDOW = 160
MAX_PARAMS = 16
DATA_PREFIX = "MOMENT_DATA_"
# Parameters whose value is a row in another table than their own name says.
ROW_TABLE_OF = {"OLD_RELIGION": "RELIGION"}


def read_params(body: bytes, start: int, lookups: Lookups) -> dict[str, int]:
    """The ``[key hash][value]`` pairs after a moment's fixed block; empty if they don't read cleanly."""
    if start + 5 > len(body):
        return {}
    count = struct.unpack_from("<I", body, start + 1)[0]
    if count > MAX_PARAMS or start + 5 + 8 * count > len(body):
        return {}
    params = {}
    for i in range(count):
        key, value = struct.unpack_from("<Ii", body, start + 5 + 8 * i)
        name = lookups.type_of(key)
        if not name or not name.startswith(DATA_PREFIX):
            return {}
        params[name[len(DATA_PREFIX) :]] = value
    return params


def decode_params(params: dict[str, int], lookups: Lookups) -> dict[str, str]:
    subjects = {}
    for key, value in params.items():
        type_name = lookups.row_type(ROW_TABLE_OF.get(key, key), value)
        if type_name:
            subjects[key] = type_name
    return subjects


def check_subjects(moments: list[Moment], lookups: Lookups) -> str | None:
    """A reason the decoded subjects can't be trusted, or None if they all make sense."""
    for m in moments:
        building = m.subjects.get("BUILDING")
        if m.type.endswith("_WONDER") and "BUILDING" in m.data and building not in lookups.wonders:
            return f"wonder moment {m.id} decodes to {building}"
        if m.type.startswith("MOMENT_RELIGION_FOUNDED") and "GREAT_PERSON_INDIVIDUAL" in m.data:
            person = m.subjects.get("GREAT_PERSON_INDIVIDUAL", "")
            if lookups.great_person_classes.get(person) != "GREAT_PERSON_CLASS_PROPHET":
                return f"religion moment {m.id} decodes its founder to {person or 'nothing'}"
        feature = m.subjects.get("FEATURE")
        if "NATURAL_WONDER" in m.type and "FEATURE" in m.data and feature not in lookups.natural_wonders:
            return f"natural wonder moment {m.id} decodes to {feature}"
    return None


def read_moments(body: bytes, lookups: Lookups, current_turn: int, map_size: tuple[int, int]) -> list[Moment]:
    hashes = lookups.hashes_of_kind("KIND_MOMENT")
    if not hashes:
        return []
    pattern = re.compile(b"|".join(re.escape(pack_u32(h)) for h in sorted(hashes)))
    width, height = map_size

    found: list[tuple[int, tuple[int, int, int, int, int, int]]] = []
    for m in pattern.finditer(body):
        pos = m.start()
        if pos + 4 + TAIL.size > len(body):
            continue
        tail = TAIL.unpack_from(body, pos + 4)
        turn, x, y, player, moment_id, _ = tail
        if not (0 <= turn <= current_turn and 0 <= player < 64 and 0 <= moment_id < 1_000_000):
            continue
        located = 0 <= x < max(width, 1) and 0 <= y < max(height, 1)
        if located or (x == NO_LOCATION and y == NO_LOCATION):
            found.append((pos, tail))

    moments: dict[int, Moment] = {}
    for i, (pos, (turn, x, y, player, moment_id, era)) in enumerate(found):
        if moment_id in moments:
            continue
        params_end = found[i + 1][0] if i + 1 < len(found) else pos + 4 + TAIL.size + PARAM_WINDOW
        params_end = min(params_end, pos + 4 + TAIL.size + PARAM_WINDOW)
        city_tag = CITY_RE.search(body, pos + 4 + TAIL.size, params_end)
        type_name = lookups.type_of(struct.unpack_from("<I", body, pos)[0]) or "UNKNOWN"
        located = x != NO_LOCATION
        params = read_params(body, pos + 4 + TAIL.size, lookups)
        moments[moment_id] = Moment(
            id=moment_id,
            type=type_name,
            name=lookups.name(type_name),
            turn=turn,
            player=player,
            x=x if located else None,
            y=y if located else None,
            city_name=lookups.city_name(city_tag.group().decode()) if city_tag else None,
            era_raw=era,
            data=params,
            subjects=decode_params(params, lookups),
        )
    return sorted(moments.values(), key=lambda mo: (mo.turn, mo.id))
