"""Historic moments: the game's own timeline (Rise & Fall / Gathering Storm).

Each moment record ends with a fixed block that starts with the moment type's
hash::

    [u32 moment type hash][i32 turn][i32 x][i32 y][i32 player][i32 id][u32 era?]

``x``/``y`` are -9999 when the moment has no map location. After that block
comes a variable-length parameter area (hashed keys), which sometimes contains
a ``LOC_CITY_NAME_*`` string naming the moment's city. Which wonder / great
person a moment refers to is somewhere in those parameters but is not decoded
yet.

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
        )
    return sorted(moments.values(), key=lambda mo: (mo.turn, mo.id))
