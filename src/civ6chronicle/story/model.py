"""The story plan: chapters, storylines and facts, all pointing back at events."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..model import GameInfo, Player

StorylineKind = Literal["war", "faith", "wonders", "civilization", "city_states", "firsts"]


class Fact(BaseModel):
    """A citable statement derived from the stat history or from counting events."""

    id: str = Field(description="Citation ID, e.g. F0012.")
    turn: int
    text: str
    values: dict[str, Any] = Field(default_factory=dict)
    sources: list[str] = Field(default_factory=list, description="Stat datasets and/or event IDs.")


class Storyline(BaseModel):
    id: str = Field(description="e.g. S03")
    kind: StorylineKind
    title: str
    actors: list[int] = Field(default_factory=list)
    turn_start: int
    turn_end: int | None = Field(None, description="None if still going at the last save.")
    end_known: bool = Field(True, description="False when the end turn is a latest-possible estimate.")
    importance: int
    events: list[str] = Field(default_factory=list, description="Event IDs, chronological.")
    summary: str = ""


class Chapter(BaseModel):
    number: int
    title: str
    era: str
    turn_start: int
    turn_end: int
    key_events: list[str] = Field(default_factory=list, description="The events the chapter should cover.")
    storylines: list[str] = Field(default_factory=list, description="Storylines active in this chapter, by importance.")
    facts: list[str] = Field(default_factory=list, description="Standings, trends and tallies for this chapter.")
    event_count: int = 0


class Story(BaseModel):
    game: GameInfo
    players: list[Player]
    protagonist: int | None = Field(None, description="Slot of the human player who saved the game.")
    importance: dict[str, int] = Field(default_factory=dict, description="Event ID -> importance 0-100.")
    reasons: dict[str, list[str]] = Field(default_factory=dict, description="Why each key event scored as it did.")
    storylines: list[Storyline] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    chapters: list[Chapter] = Field(default_factory=list)
