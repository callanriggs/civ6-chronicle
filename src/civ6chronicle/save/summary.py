"""The game's own statistics history (Hall of Fame / replay datasets).

Found after the string ``GAME_SUMMARY`` in the main block. It holds the whole
history of the game from turn 1, so a single late save is enough for charts::

    [u32 12]"GAME_SUMMARY"[u32 3][u32 dataset count]
    per dataset:
        [u32 len]"REPLAYDATASET_*"  [u32 len]"LOC_*" (display label)
        [u32 0][u8 ?][u32 kind]     kind 1 = value every turn, 2 = event counter
        [u32 row count] rows of [i32 player][i32 turn][i32 value * 256]

For event counters a row means "this player did it N times on this turn"
(e.g. TOTALWONDERSBUILT, TOTALCITIESCAPTURED, GREATPEOPLEEARNED).

Discovered for this project; not documented in Civ6EGRM.
"""

from __future__ import annotations

import struct

from ..model import StatSeries
from .binary import fixed, u32

MARKER = b"\x0c\x00\x00\x00GAME_SUMMARY"
ROW = struct.Struct("<iii")
KINDS = {1: "per_turn", 2: "event_count"}


def read_stats(body: bytes, current_turn: int) -> list[StatSeries]:
    pos = body.find(MARKER)
    if pos < 0:
        raise ValueError("GAME_SUMMARY section not found")
    pos += len(MARKER)
    count = u32(body, pos + 4)
    if not 0 < count < 200:
        raise ValueError(f"implausible dataset count {count}")
    pos += 8

    series = []
    for _ in range(count):
        name, pos = _string(body, pos)
        label, pos = _string(body, pos)
        if not name.startswith("REPLAYDATASET_"):
            raise ValueError(f"unexpected dataset name {name!r}")
        kind = KINDS.get(u32(body, pos + 5), "unknown")
        rows_n = u32(body, pos + 9)
        pos += 13
        if rows_n > 2_000_000:
            raise ValueError(f"implausible row count {rows_n} in {name}")
        rows = []
        for i in range(rows_n):
            player, turn, value = ROW.unpack_from(body, pos + 12 * i)
            if not (0 <= player < 64 and 0 <= turn <= current_turn):
                raise ValueError(f"bad row ({player}, {turn}) in {name}")
            rows.append((player, turn, fixed(value)))
        pos += 12 * rows_n
        series.append(StatSeries(dataset=name, label=label or None, kind=kind, rows=rows))  # type: ignore[arg-type]
    return series


def _string(body: bytes, pos: int) -> tuple[str, int]:
    length = u32(body, pos)
    if length > 200:
        raise ValueError(f"implausible string length {length} at {pos}")
    return body[pos + 4 : pos + 4 + length].decode("utf-8", "replace"), pos + 4 + length
