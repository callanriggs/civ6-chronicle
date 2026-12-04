"""Importance scores: how much each event matters to the story, 0-100.

A score is a base value for the event's type, adjusted by a few named factors.
Every adjustment is recorded, so a score can always be explained.
Historic moments use the game's own rating of them (era score and interest level).
"""

from __future__ import annotations

from collections import Counter

from ..events.model import Event
from ..lookups import Lookups
from ..model import Player

BASE: dict[str, int] = {
    "PLAYER_ELIMINATED": 95,
    "CITY_CAPTURED": 70,
    "CITY_RAZED": 65,
    "RELIGION_FOUNDED": 60,
    "ERA_STARTED": 60,
    "WAR_DECLARED": 50,
    "PEACE_MADE": 50,
    "CITY_TRANSFERRED": 45,
    "ALLIANCE_FORMED": 45,
    "WONDER_BUILT": 45,
    "ALLIANCE_ENDED": 35,
    "PANTHEON_FOUNDED": 30,
    "DENOUNCED": 30,
    "CITY_FOUNDED": 25,
    "FRIENDSHIP_DECLARED": 25,
    "GREAT_PERSON_EARNED": 25,
    "SUZERAIN_CHANGED": 20,
    "TERRITORY_CHANGED": 15,
}
MINOR_KINDS = ("city_state", "free_cities", "barbarian")


def moment_base(moment_type: str, lookups: Lookups) -> int:
    era_score, interest = lookups.moment_scores.get(moment_type, (0, 0))
    if "BATTLE_FOUGHT" in moment_type or "SHIP_SUNK" in moment_type:
        return 3
    return min(60, 6 + era_score * 8 + interest * 3)


def score_events(
    events: list[Event], players: list[Player], lookups: Lookups, protagonist: int | None = None
) -> dict[str, tuple[int, list[str]]]:
    """Return {event id: (score, reasons)}."""
    kinds = {p.slot: p.kind for p in players}
    first_city: set[str] = set()
    seen: set[int] = set()
    for ev in events:  # chronological: the first city of each player is its capital
        if ev.type == "CITY_FOUNDED" and ev.actors and ev.actors[0] not in seen:
            seen.add(ev.actors[0])
            first_city.add(ev.id)
    declarations_per_turn = Counter(ev.turn for ev in events if ev.type == "WAR_DECLARED")

    out: dict[str, tuple[int, list[str]]] = {}
    for ev in events:
        if ev.type == "MOMENT":
            score = moment_base(ev.details.get("moment_type", ""), lookups)
            reasons = [f"moment rated {score} by the game's era score"]
        else:
            score = BASE.get(ev.type, 20)
            reasons = [f"{ev.type.lower()} base {score}"]

        def adjust(delta: int, why: str, reasons: list[str] = reasons) -> None:
            nonlocal score
            score += delta
            reasons.append(f"{delta:+d} {why}")

        majors = [a for a in ev.actors if kinds.get(a) == "major"]
        if ev.actors and not majors and ev.type != "ERA_STARTED":
            adjust(-round(score * 0.6), "no major civilization involved")
        elif ev.type in ("WAR_DECLARED", "PEACE_MADE") and len(majors) == 1:
            adjust(-20, "only one side is a major civilization")
        if ev.type == "WAR_DECLARED" and declarations_per_turn[ev.turn] >= 5:
            adjust(-10, "one of many declarations that turn")
        if ev.id in first_city:
            adjust(+25, "first city (capital)")
        if ev.details.get("first_in_world"):
            adjust(+15, "first in the world")
        if ev.details.get("from_past_era"):
            adjust(-10, "from a past era")
        if ev.type == "CITY_CAPTURED" and any(s.startswith("moment:") for s in ev.sources):
            adjust(+15, "a capital fell")
        if ev.type == "TERRITORY_CHANGED":
            adjust(min(35, ev.details.get("tiles", 0)), "tiles changed hands")
        if ev.type == "ERA_STARTED":
            special = [a for a in ev.details.get("ages", {}).values() if a != "normal"]
            adjust(min(15, 3 * len(special)), "golden, dark or heroic ages")
        if protagonist is not None and protagonist in ev.actors and score >= 10:
            adjust(+10, "involves the player")
        out[ev.id] = (max(0, min(100, score)), reasons)
    return out
