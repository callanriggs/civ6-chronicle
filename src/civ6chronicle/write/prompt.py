"""Build the prompt for one chapter.

Claude only sees material it may cite: the chapter's key events, the important
events of its active storylines, and the chapter's facts. Everything shown has
an ID; anything else is outside the chapter and cannot be cited.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..events.model import Event, EventLog
from ..story.model import Chapter, Story

STORYLINE_EVENT_MIN = 25  # storyline events below this importance are left out
WORDS_PER_EVENT = 12
MIN_WORDS, MAX_WORDS = 150, 900

SYSTEM = """You are the chronicler of a game of Sid Meier's Civilization VI, writing one chapter of its \
history as an illustrated book. Write vivid, readable narrative history in the past tense, like a popular \
history book: causes and consequences, rivalries, turning points. The reader may not know the game; \
avoid game jargon where a plain word works (say "the city-state of Brussels", not "minor civ").

Grounding rules - these are checked by a program, and text that breaks them is deleted:
1. Every claim must cite the IDs of the events (E0123) or facts (F0012) it is based on, and only IDs given \
in the material. Never cite an ID you were not given.
2. Say nothing the cited items do not support. You may describe significance, mood and connections between \
cited events, but do not invent battles, leaders' words, motives, names of wonders, great people or \
religions, or anything else that is not in the material. If the material says "a wonder", do not name it.
3. Name a civilization or city in a claim only if one of its cited items involves it.
4. If you mention a turn number, it must be the turn of a cited item. Prefer phrases like "early in the \
era" or "soon after" over turn numbers.
5. Keep each claim to one or two sentences, so its citations stay precise.
6. Only events marked "World's First" or "the first in the world" were firsts for the whole world. Events \
marked "a first for <civilization>" were only that civilization's own first: never present them as world firsts.

The player whose game this is leads one civilization (the protagonist); give it the most attention, \
but tell the whole world's story."""


@dataclass
class ChapterPrompt:
    chapter: Chapter
    user: str
    allowed: set[str] = field(default_factory=set)
    target_words: int = 300


def _event_line(ev: Event, importance: int) -> dict:
    line = {"id": ev.id, "turn": ev.turn, "what": ev.summary, "importance": importance}
    if ev.turn_range:
        line["turn"] = f"{ev.turn_range[0]}-{ev.turn_range[1]} (exact turn unknown)"
    if ev.city:
        line["city"] = ev.city
    return line


def build_prompt(log: EventLog, story: Story, chapter: Chapter, previous_summary: str | None) -> ChapterPrompt:
    events = {e.id: e for e in log.events}
    lines = {s.id: s for s in story.storylines}
    facts = {f.id: f for f in story.facts}
    imp = story.importance

    in_chapter = lambda eid: chapter.turn_start <= events[eid].turn <= chapter.turn_end  # noqa: E731
    key = list(chapter.key_events)
    storylines = []
    for sid in chapter.storylines:
        s = lines[sid]
        here = [eid for eid in s.events if in_chapter(eid) and imp.get(eid, 0) >= STORYLINE_EVENT_MIN]
        storylines.append(
            {
                "id": s.id,
                "title": s.title,
                "whole_story_so_far": s.summary,
                "events_this_chapter": here,
            }
        )
        key.extend(eid for eid in here if eid not in key)
    key.sort(key=lambda eid: (events[eid].turn, eid))

    players = []
    for p in story.players:
        if p.kind not in ("major", "city_state"):
            continue
        entry = {"civilization": p.civilization_name, "kind": p.kind.replace("_", "-")}
        if p.kind == "major" and p.leader_name:
            entry["leader"] = p.leader_name
        if p.slot == story.protagonist:
            entry["protagonist"] = True
        players.append(entry)

    target = max(MIN_WORDS, min(MAX_WORDS, WORDS_PER_EVENT * len(key)))
    material = {
        "game": {
            "speed": log.game.game_speed,
            "map": log.game.map_script,
            "difficulty": log.game.difficulty,
        },
        "civilizations": players,
        "chapter": {
            "number": chapter.number,
            "era": chapter.era,
            "turns": f"{chapter.turn_start}-{chapter.turn_end}",
            "is_last_chapter_so_far": chapter.number == len(story.chapters),
        },
        "story_so_far": previous_summary or "This is the first chapter.",
        "storylines": storylines,
        "events": [_event_line(events[eid], imp.get(eid, 0)) for eid in key],
        "facts": [{"id": fid, "text": facts[fid].text} for fid in chapter.facts],
    }
    user = (
        f"Write chapter {chapter.number}, about the {chapter.era}, in about {target} words "
        f"(4 to {max(4, target // 70)} paragraphs). Choose a fitting title. Finish with "
        "summary_for_next_chapter: three to five sentences the next chapter's writer needs to continue "
        "the story.\n\nMaterial:\n" + json.dumps(material, ensure_ascii=False, indent=1)
    )
    return ChapterPrompt(chapter=chapter, user=user, allowed=set(key) | set(chapter.facts), target_words=target)


OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "paragraphs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claims": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "text": {"type": "string"},
                                "cites": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["text", "cites"],
                            "additionalProperties": False,
                        },
                    }
                },
                "required": ["claims"],
                "additionalProperties": False,
            },
        },
        "summary_for_next_chapter": {"type": "string"},
    },
    "required": ["title", "paragraphs", "summary_for_next_chapter"],
    "additionalProperties": False,
}
