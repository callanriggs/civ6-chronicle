"""Phase 3: score events by importance, group them into storylines and plan chapters."""

from __future__ import annotations

from ..events.model import EventLog
from ..lookups import Lookups, default_lookups
from .chapters import build_chapters
from .model import Chapter, Fact, Story, Storyline
from .score import score_events
from .storylines import build_storylines

__all__ = ["Chapter", "Fact", "Story", "Storyline", "build_story", "find_protagonist"]


def find_protagonist(log: EventLog) -> int | None:
    """The human player who saved the game, from the save's local leader."""
    if not log.game.local_leader:
        return None
    return next((p.slot for p in log.players if p.kind == "major" and p.leader == log.game.local_leader), None)


def build_story(log: EventLog, lookups: Lookups | None = None) -> Story:
    lookups = lookups or default_lookups()
    protagonist = find_protagonist(log)
    scored = score_events(log.events, log.players, lookups, protagonist)
    importance = {eid: s for eid, (s, _) in scored.items()}
    storylines = build_storylines(log, importance)
    chapters, facts = build_chapters(log, importance, storylines, protagonist)
    key = {eid for c in chapters for eid in c.key_events}
    return Story(
        game=log.game,
        players=log.players,
        protagonist=protagonist,
        importance=importance,
        reasons={eid: scored[eid][1] for eid in sorted(key)},
        storylines=storylines,
        facts=facts,
        chapters=chapters,
    )
