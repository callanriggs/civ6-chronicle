"""Events: the citable facts the history book is built from."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..model import GameInfo, Player, StatSeries

EventType = Literal[
    # cities
    "CITY_FOUNDED",
    "CITY_CAPTURED",
    "CITY_RAZED",
    "CITY_TRANSFERRED",
    # war and diplomacy
    "WAR_DECLARED",
    "PEACE_MADE",
    "ALLIANCE_FORMED",
    "ALLIANCE_ENDED",
    "FRIENDSHIP_DECLARED",
    "DENOUNCED",
    "SUZERAIN_CHANGED",
    # achievements
    "WONDER_BUILT",
    "GREAT_PERSON_EARNED",
    "PANTHEON_FOUNDED",
    "RELIGION_FOUNDED",
    # the world
    "ERA_STARTED",
    "TERRITORY_CHANGED",
    "PLAYER_ELIMINATED",
    "MOMENT",
]

# Order of event types within one turn (causes before consequences).
TYPE_ORDER = {t: i for i, t in enumerate(EventType.__args__)}  # type: ignore[attr-defined]


class Event(BaseModel):
    id: str = Field("", description="Short citation ID, e.g. E0042. Assigned in chronological order.")
    key: str = Field(description="Stable identity built from the event's content, used to de-duplicate.")
    turn: int = Field(description="Turn the event happened, or the earliest possible turn if inexact.")
    turn_range: tuple[int, int] | None = Field(None, description="Set when the exact turn is unknown.")
    type: EventType
    actors: list[int] = Field(default_factory=list, description="Player slots; the one who acted comes first.")
    city: str | None = None
    x: int | None = None
    y: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list, description="Where in the save(s) this was read.")
    summary: str = Field("", description="One plain-English line, for humans and prompts.")

    @property
    def exact(self) -> bool:
        return self.turn_range is None


class EventLog(BaseModel):
    game: GameInfo
    players: list[Player]
    saves: list[str] = Field(default_factory=list, description="Save files used, oldest first.")
    turns_with_saves: list[int] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    ongoing_wars: list[tuple[int, int]] = Field(default_factory=list, description="Pairs at war in the latest save.")
    notes: list[str] = Field(default_factory=list)
    stats: list[StatSeries] = Field(
        default_factory=list, description="Per-turn stat history from turn 1 (score, science, culture...)."
    )
