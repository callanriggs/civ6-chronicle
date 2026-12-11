"""Checks against real save files. Skipped unless CIV6_SAVES_DIR is set.

    CIV6_SAVES_DIR="C:/Users/<you>/Documents/My Games/Sid Meier's Civilization VI/Saves/Single/auto" pytest

Every *.Civ6Save under the folder (recursively) is parsed. Saves in the same
folder are assumed to be consecutive turns of one game.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from functools import cache
from pathlib import Path

import pytest

from civ6chronicle.model import SaveSnapshot
from civ6chronicle.parse import parse_save

pytestmark = pytest.mark.integration

SAVES_DIR = os.environ.get("CIV6_SAVES_DIR")
SAVES = sorted(Path(SAVES_DIR).rglob("*.Civ6Save")) if SAVES_DIR else []

if not SAVES:
    pytest.skip("set CIV6_SAVES_DIR to a folder of .Civ6Save files", allow_module_level=True)


@cache
def parsed(path: Path) -> SaveSnapshot:
    return parse_save(path)


@pytest.mark.parametrize("path", SAVES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_save_parses_cleanly(path: Path):
    s = parsed(path)
    m = re.search(r"AutoSave_(\d+)", path.stem)
    if m:
        assert s.game.turn == int(m.group(1))
    if s.game.turn == 1:  # nothing played yet: no players to list, little else to check
        assert s.warnings == ["players: unknown before the first turn is played (turn 1 save)"]
        assert s.map is not None and s.map.tiles
        return
    assert s.warnings == []

    majors = [p for p in s.players if p.kind == "major"]
    assert len(majors) >= 2
    assert all(p.civilization and p.leader for p in majors)
    slots = {p.slot for p in s.players}

    assert s.map is not None
    assert len(s.map.tiles) == s.map.width * s.map.height
    assert all(t.terrain for t in s.map.tiles), "every tile should have a known terrain"
    assert {t.owner for t in s.map.tiles if t.owner is not None} <= slots

    assert s.cities, "every game has at least one city"
    assert {c.tile_owner for c in s.cities if c.tile_owner is not None} <= slots
    assert all(any(c.tile_owner == p.slot for c in s.cities) for p in majors if p.alive and p.cities_owned)

    assert s.diplomacy
    assert all(d.player in slots and d.other in slots for d in s.diplomacy)
    assert all(0 <= w.turn <= s.game.turn for w in s.wars)

    assert len(s.stats) >= 20
    score = next(x for x in s.stats if x.dataset == "REPLAYDATASET_SCOREPERTURN")
    assert max(t for _, t, _ in score.rows) == s.game.turn - 1

    assert all(0 <= mo.turn <= s.game.turn for mo in s.moments)
    assert len({mo.id for mo in s.moments}) == len(s.moments)


def _games() -> dict[Path, list[Path]]:
    by_folder: dict[Path, list[Path]] = defaultdict(list)
    for path in SAVES:
        by_folder[path.parent].append(path)
    return {k: v for k, v in by_folder.items() if len(v) >= 2}


@pytest.mark.parametrize("folder", list(_games()), ids=lambda p: p.name)
def test_history_is_consistent_between_turns(folder: Path):
    """Within one game, later saves must extend (not rewrite) the stat history and timeline."""
    snaps = sorted((parsed(p) for p in _games()[folder]), key=lambda s: s.game.turn)
    for earlier, later in zip(snaps, snaps[1:], strict=False):
        if earlier.players:  # a turn 1 save has none
            assert [p.civilization for p in earlier.players] == [p.civilization for p in later.players]

        old = {x.dataset: set(x.rows) for x in earlier.stats}
        new = {x.dataset: set(x.rows) for x in later.stats}
        for dataset, rows in old.items():
            assert rows <= new[dataset], f"{dataset} lost rows between turns {earlier.game.turn}->{later.game.turn}"

        old_moments = {m.id: (m.type, m.turn, m.player) for m in earlier.moments}
        new_moments = {m.id: (m.type, m.turn, m.player) for m in later.moments}
        missing = [i for i in old_moments if new_moments.get(i) != old_moments[i]]
        assert not missing, f"moments changed or vanished: {missing[:5]}"


@pytest.mark.parametrize("folder", list(_games()), ids=lambda p: p.name)
def test_event_log(folder: Path):
    from civ6chronicle.events.detect import detect_events
    from civ6chronicle.events.diff import TurnState

    snaps = sorted((parsed(p) for p in _games()[folder]), key=lambda s: s.game.turn)
    latest = snaps[-1]
    log = detect_events(latest, [TurnState.from_snapshot(s) for s in snaps])

    assert [e.id for e in log.events] == [f"E{n:04d}" for n in range(1, len(log.events) + 1)]
    assert len({e.key for e in log.events}) == len(log.events)
    assert [e.turn for e in log.events] == sorted(e.turn for e in log.events)
    slots = {p.slot for p in log.players}
    for e in log.events:
        assert e.sources and e.summary, e
        assert set(e.actors) <= slots, e
        assert 0 <= e.turn < latest.game.turn, e
        if e.turn_range:
            assert e.turn_range[0] <= e.turn_range[1] < latest.game.turn, e

    def total(suffix: str) -> int:
        series = [x for x in latest.stats if x.dataset.endswith(suffix)]
        return round(sum(v for _, _, v in series[0].rows)) if series else 0

    def count(t: str) -> int:
        return sum(1 for e in log.events if e.type == t)

    # Every counted achievement appears once.
    assert count("WONDER_BUILT") >= total("TOTALWONDERSBUILT")
    assert count("RELIGION_FOUNDED") >= total("TOTALRELIGIONSFOUNDED")
    assert count("PANTHEON_FOUNDED") >= total("TOTALPANTHEONSFOUNDED")
    # Every city on the map has a founding (or, for a city-state's city, which is not in the
    # register until a civilization takes it, a capture), and every capture counter is used.
    taken = sum(1 for e in log.events if e.details.get("first_record_after_capture"))
    assert count("CITY_FOUNDED") + taken >= len({c.location for c in latest.cities})
    captured_events = [
        e
        for e in log.events
        if e.type in ("CITY_CAPTURED", "CITY_RAZED") and any("TOTALCITIESCAPTURED" in s for s in e.sources)
    ]
    assert len(captured_events) == total("TOTALCITIESCAPTURED")


@pytest.mark.parametrize("folder", list(_games()), ids=lambda p: p.name)
def test_story_plan(folder: Path):
    from civ6chronicle.events.detect import detect_events
    from civ6chronicle.events.diff import TurnState
    from civ6chronicle.story import build_story
    from civ6chronicle.story.chapters import city_counts

    snaps = sorted((parsed(p) for p in _games()[folder]), key=lambda s: s.game.turn)
    latest = snaps[-1]
    log = detect_events(latest, [TurnState.from_snapshot(s) for s in snaps])
    story = build_story(log)

    events = {e.id for e in log.events}
    assert set(story.importance) == events
    lines = {s.id for s in story.storylines}
    facts = {f.id for f in story.facts}
    for line in story.storylines:
        assert line.events and set(line.events) <= events
    # Chapters cover the whole game without gaps, and only reference things that exist.
    assert story.chapters[0].turn_start == 1 and story.chapters[-1].turn_end == latest.game.turn - 1
    for a, b in zip(story.chapters, story.chapters[1:], strict=False):
        assert b.turn_start == a.turn_end + 1
    for ch in story.chapters:
        assert ch.key_events and set(ch.key_events) <= events
        assert set(ch.storylines) <= lines and set(ch.facts) <= facts
    # Replaying city events reproduces the cities on the map at the last save.
    final = city_counts(log.events)[-1][1]
    for p in latest.players:
        if p.kind == "major":
            assert final[p.slot] == p.cities_owned, p.civilization_name
