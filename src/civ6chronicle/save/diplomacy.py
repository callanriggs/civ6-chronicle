"""Diplomatic states between players, and war declarations.

Diplomatic state records::

    [u32 5][u32 player][u32 other][u32 length]"DIPLO_STATE_<STATE>"

The real table is one run of records per player, with ``other`` counting up
(0, 1, 2...). Records with the same layout also appear elsewhere (e.g. inside
friendship deals) and can disagree with the table, so only runs are used.

War declaration records follow an 8-byte tag (repeated 4-byte hash)::

    AC 1E DF EB AC 1E DF EB [u32 turn][u32 attacker][u32 ?][u32 defender]

Credit: both layouts from Civ6EGRM (SamuelH91, MIT).
"""

from __future__ import annotations

import re

from ..model import DiploRelation, WarDeclaration
from .binary import u32

DIPLO_RE = re.compile(rb"DIPLO_STATE_([A-Z_]+)")
WAR_TAG = b"\xac\x1e\xdf\xeb\xac\x1e\xdf\xeb"
MAX_SLOT = 64


MIN_RUN = 5
RUN_GAP = 2000


def read_diplomacy(body: bytes, players: set[int] | None = None) -> list[DiploRelation]:
    records: list[tuple[int, int, int, str]] = []
    for m in DIPLO_RE.finditer(body):
        rec = m.start() - 16
        if rec < 0 or u32(body, rec) != 5:
            continue
        player, other, length = u32(body, rec + 4), u32(body, rec + 8), u32(body, rec + 12)
        if player < MAX_SLOT and other < MAX_SLOT and length == len("DIPLO_STATE_") + len(m.group(1)):
            records.append((rec, player, other, m.group(1).decode()))

    # Split into runs: same player, rising `other`, records close together.
    runs: list[list[tuple[int, int, int, str]]] = []
    for rec in records:
        last = runs[-1][-1] if runs else None
        if last and rec[1] == last[1] and rec[2] > last[2] and rec[0] - last[0] < RUN_GAP:
            runs[-1].append(rec)
        else:
            runs.append([rec])

    found: dict[tuple[int, int], str] = {}
    for run in runs:
        if len(run) < MIN_RUN:
            continue
        for _, player, other, state in run:
            if player == other or (players is not None and (player not in players or other not in players)):
                continue
            found.setdefault((player, other), state)
    return [DiploRelation(player=p, other=o, state=s) for (p, o), s in sorted(found.items())]


def read_wars(body: bytes, current_turn: int) -> list[WarDeclaration]:
    seen: set[tuple[int, int, int]] = set()
    wars = []
    pos = body.find(WAR_TAG)
    while pos >= 0:
        base = pos + len(WAR_TAG)
        turn, attacker, defender = u32(body, base), u32(body, base + 4), u32(body, base + 12)
        key = (turn, attacker, defender)
        if 0 <= turn <= current_turn and attacker < MAX_SLOT and defender < MAX_SLOT and key not in seen:
            seen.add(key)
            wars.append(WarDeclaration(turn=turn, attacker=attacker, defender=defender))
        pos = body.find(WAR_TAG, base)
    wars.sort(key=lambda w: (w.turn, w.attacker, w.defender))
    return wars
