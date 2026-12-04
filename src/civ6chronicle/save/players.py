"""Players: slots, civilizations, leaders, and the current turn.

* The header holds one block of entries per player *slot*, including city
  states that were offered but not placed. Each block has a slot number (int
  entry), a civilization type and a leader type (string entries).
* Near the start of the main block is a table of 64 ``i32`` values, one per
  slot (-1 = slot unused). The highest value is the last completed turn, so the
  current turn is that + 1. Individual values can lag (the human player's did
  in one test game), so they are NOT used to decide whether a player is alive;
  ``parse.py`` derives that from tile and city ownership.

Credit: the civ/leader key hashes come from Civ6EGRM (SamuelH91, MIT).
"""

from __future__ import annotations

from ..lookups import Lookups
from ..model import BARBARIAN_SLOT, FREE_CITIES_SLOT, Player, PlayerKind
from .binary import i32, pack_u32
from .container import (
    KEY_CIV_ADJECTIVE,
    KEY_CIV_TYPE,
    KEY_LEADER_TYPE,
    KEY_PLAYER_SLOT,
    SaveContainer,
    SaveFormatError,
)

TURN_TABLE_KEY = 0xF3E6941E
SLOTS = 64


def read_turn_table(body: bytes) -> list[int]:
    """Last completed turn per slot, from the table near the start of the body."""
    pos = body.find(pack_u32(TURN_TABLE_KEY), 0, 4096)
    if pos < 0:
        raise SaveFormatError("turn table not found")
    start = pos + 12
    return [i32(body, start + 4 * i) for i in range(SLOTS)]


def current_turn(turn_table: list[int]) -> int:
    """The turn about to be played. Before anyone has played a turn, every entry is -1: turn 1."""
    if len(turn_table) != SLOTS:
        raise SaveFormatError("turn table not found")
    played = [t for t in turn_table if t >= 0]
    return max(played) + 1 if played else 1


def read_players(save: SaveContainer, lookups: Lookups) -> list[Player]:
    table = read_turn_table(save.body)

    # Each header player block starts at its civilization-adjective entry. The
    # slot number is the last slot entry before it; civ and leader types follow.
    blocks = [pos for pos, _ in save.header_strings(KEY_CIV_ADJECTIVE)]
    slots = save.header_ints(KEY_PLAYER_SLOT)
    civs = save.header_strings(KEY_CIV_TYPE)
    leaders = save.header_strings(KEY_LEADER_TYPE)

    by_slot: dict[int, tuple[str | None, str | None]] = {}
    for i, start in enumerate(blocks):
        end = blocks[i + 1] if i + 1 < len(blocks) else len(save.header)
        slot = next((v for p, v in reversed(slots) if p < start), None)
        civ = next((t for p, t in civs if start < p < end), None)
        leader = next((t for p, t in leaders if start < p < end), None)
        if slot is not None and 0 <= slot < SLOTS and slot not in by_slot:
            by_slot[slot] = (civ, leader)

    players = []
    for slot, last in enumerate(table):
        if last < 0:
            continue
        civ, leader = by_slot.get(slot, (None, None))
        kind = _kind(slot, civ, leader)
        if kind == "free_cities":
            civ_name, leader_name = "Free Cities", None
        elif kind == "barbarian":
            civ_name, leader_name, leader = "Barbarians", None, None
        else:
            civ_name, leader_name = lookups.name(civ), lookups.name(leader)
        players.append(
            Player(
                slot=slot,
                kind=kind,
                civilization=civ,
                civilization_name=civ_name,
                leader=leader,
                leader_name=leader_name,
            )
        )
    return players


def _kind(slot: int, civ: str | None, leader: str | None) -> PlayerKind:
    if slot == BARBARIAN_SLOT or civ == "CIVILIZATION_BARBARIAN":
        return "barbarian"
    if slot == FREE_CITIES_SLOT or civ == "CIVILIZATION_FREE_CITIES":
        return "free_cities"
    if leader and leader.startswith("LEADER_MINOR_CIV_"):
        return "city_state"
    return "major"
