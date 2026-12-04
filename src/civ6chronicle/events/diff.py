"""Events found by comparing two saves of the same game.

Some things exist only as current state, so they can only be seen changing
between saves: peace, alliances, friendships, denunciations, city-state
suzerains, territory changing hands and players being eliminated. Comparing
saves also pins down exactly when city-register records appeared.

A save made at the start of turn N reflects everything up to the end of turn
N-1, so a change between saves at turns A and B happened in turns A..B-1:
exact when the saves are consecutive.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..model import SaveSnapshot
from .model import Event

TERRITORY_MIN_TILES = 3


@dataclass(frozen=True)
class TurnState:
    """The parts of a save needed for comparison (small enough to keep one per turn)."""

    turn: int
    majors: frozenset[int]
    city_states: frozenset[int]
    alive: dict[int, bool]
    diplomacy: dict[tuple[int, int], str]
    owners: tuple[int | None, ...]
    register: frozenset[int] = field(default_factory=frozenset)

    @classmethod
    def from_snapshot(cls, snap: SaveSnapshot) -> TurnState:
        return cls(
            turn=snap.game.turn,
            majors=frozenset(p.slot for p in snap.players if p.kind == "major"),
            city_states=frozenset(p.slot for p in snap.players if p.kind == "city_state"),
            alive={p.slot: bool(p.alive) for p in snap.players if p.alive is not None},
            diplomacy={(d.player, d.other): d.state for d in snap.diplomacy},
            owners=tuple(t.owner for t in snap.map.tiles) if snap.map else (),
            register=frozenset(c.register_index for c in snap.cities if c.register_index is not None),
        )


def is_war(state: str | None) -> bool:
    return state is not None and "WAR" in state.split("_")


def at_war(s: TurnState, a: int, b: int) -> bool:
    return is_war(s.diplomacy.get((a, b))) or is_war(s.diplomacy.get((b, a)))


def has_state(s: TurnState, a: int, b: int, state: str) -> bool:
    return s.diplomacy.get((a, b)) == state or s.diplomacy.get((b, a)) == state


def suzerains(s: TurnState) -> dict[int, int | None]:
    out: dict[int, int | None] = {}
    for cs in s.city_states:
        out[cs] = next((m for m in sorted(s.majors) if has_state(s, m, cs, "MAX_INFLUENCE")), None)
    return out


def diff_events(a: TurnState, b: TurnState) -> list[Event]:
    first, last = a.turn, b.turn - 1
    rng = None if first == last else (first, last)
    window = f"diff:T{a.turn}->T{b.turn}"

    def event(key: str, type_: str, actors: list[int], details: dict | None = None, what: str = "") -> Event:
        return Event(
            key=f"{type_}:{key}",
            turn=first,
            turn_range=rng,
            type=type_,
            actors=actors,  # type: ignore[arg-type]
            details=details or {},
            sources=[f"{window}:{what}"],
        )

    events: list[Event] = []
    players = sorted((a.majors | a.city_states) & (b.majors | b.city_states))

    # War and peace between any two players; other relationships between majors.
    for i, p in enumerate(players):
        for q in players[i + 1 :]:
            if at_war(a, p, q) and not at_war(b, p, q):
                events.append(event(f"{first}:{p}:{q}", "PEACE_MADE", [p, q], what="diplomacy"))
            elif not at_war(a, p, q) and at_war(b, p, q):
                events.append(
                    event(f"{first}:{p}:{q}", "WAR_DECLARED", [p, q], {"direction_unknown": True}, "diplomacy")
                )
            if p in a.majors and q in a.majors:
                for state, formed, ended in (
                    ("ALLIED", "ALLIANCE_FORMED", "ALLIANCE_ENDED"),
                    ("DECLARED_FRIEND", "FRIENDSHIP_DECLARED", None),
                ):
                    before, after = has_state(a, p, q, state), has_state(b, p, q, state)
                    if after and not before:
                        events.append(event(f"{first}:{p}:{q}", formed, [p, q], what="diplomacy"))
                    elif before and not after and ended:
                        events.append(event(f"{first}:{p}:{q}", ended, [p, q], what="diplomacy"))
                for src, dst in ((p, q), (q, p)):
                    if b.diplomacy.get((src, dst)) == "DENOUNCED" and a.diplomacy.get((src, dst)) != "DENOUNCED":
                        events.append(event(f"{first}:{src}:{dst}", "DENOUNCED", [src, dst], what="diplomacy"))

    # City-state suzerains.
    before_s, after_s = suzerains(a), suzerains(b)
    for cs, new in after_s.items():
        old = before_s.get(cs)
        if new != old and cs in before_s:
            actors = [x for x in (new, cs, old) if x is not None]
            events.append(
                event(
                    f"{first}:{cs}", "SUZERAIN_CHANGED", actors, {"city_state": cs, "new": new, "old": old}, "diplomacy"
                )
            )

    # Territory taken from another player.
    if a.owners and len(a.owners) == len(b.owners):
        moved: dict[tuple[int, int], int] = {}
        for old, new in zip(a.owners, b.owners, strict=True):
            if old is not None and new is not None and old != new:
                moved[(new, old)] = moved.get((new, old), 0) + 1
        for (gainer, loser), n in sorted(moved.items()):
            if n >= TERRITORY_MIN_TILES:
                events.append(
                    event(f"{first}:{gainer}:{loser}", "TERRITORY_CHANGED", [gainer, loser], {"tiles": n}, "map")
                )

    # Eliminations.
    for p in players:
        if a.alive.get(p) and b.alive.get(p) is False:
            events.append(event(f"{p}", "PLAYER_ELIMINATED", [p], what="players"))
    return events


def register_windows(states: list[TurnState]) -> dict[int, tuple[int, int]]:
    """For each city-register record, the turns during which it first appeared."""
    windows: dict[int, tuple[int, int]] = {}
    for a, b in zip(states, states[1:], strict=False):
        for idx in b.register - a.register:
            windows.setdefault(idx, (a.turn, b.turn - 1))
    return windows
