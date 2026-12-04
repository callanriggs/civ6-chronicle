"""Importance scoring, storylines and chapter planning on a small synthetic event log."""

from __future__ import annotations

from civ6chronicle.events.model import Event, EventLog
from civ6chronicle.lookups import Lookups
from civ6chronicle.model import GameInfo, Player, StatSeries
from civ6chronicle.story import build_story, find_protagonist
from civ6chronicle.story.chapters import city_counts, era_bounds
from civ6chronicle.story.score import score_events

LOOKUPS = Lookups(
    {
        "types": {},
        "names": {},
        "moment_scores": {"MOMENT_FIND_NATURAL_WONDER": [1, 3], "MOMENT_BATTLE_FOUGHT": [0, 1]},
    }
)

PLAYERS = [
    Player(slot=0, kind="major", civilization_name="Korea", leader="LEADER_SEONDEOK", leader_name="Seondeok"),
    Player(slot=1, kind="major", civilization_name="Japan", leader="LEADER_HOJO"),
    Player(slot=2, kind="major", civilization_name="Egypt", leader="LEADER_CLEOPATRA"),
    Player(slot=9, kind="city_state", civilization_name="Zanzibar"),
]


def ev(n: int, turn: int, type_: str, actors: list[int], **kw) -> Event:
    kw.setdefault("sources", ["test"])
    return Event(
        id=f"E{n:04d}", key=f"{type_}:{n}", turn=turn, type=type_, actors=actors, summary=f"{type_} {actors}", **kw
    )


def log_fixture() -> EventLog:
    events = [
        ev(1, 1, "CITY_FOUNDED", [0], city="Gyeongju"),
        ev(2, 1, "CITY_FOUNDED", [1], city="Kyoto"),
        ev(3, 1, "CITY_FOUNDED", [2], city="Thebes"),
        ev(4, 5, "CITY_FOUNDED", [1], city="Osaka"),
        ev(5, 8, "MOMENT", [2], details={"moment_type": "MOMENT_FIND_NATURAL_WONDER"}),
        ev(6, 9, "MOMENT", [0], details={"moment_type": "MOMENT_BATTLE_FOUGHT"}),
        ev(7, 10, "WAR_DECLARED", [1, 0]),
        ev(8, 11, "WAR_DECLARED", [9, 1]),
        ev(9, 15, "CITY_CAPTURED", [0, 1], city="Kyoto", sources=["stats", "moment:3"]),
        ev(
            10,
            20,
            "ERA_STARTED",
            [0, 1, 2],
            details={"era": "Classical Era", "ages": {"0": "golden", "1": "dark", "2": "normal"}},
        ),
        ev(11, 22, "RELIGION_FOUNDED", [2], details={"first_in_world": True}),
        ev(12, 25, "PEACE_MADE", [0, 1]),
        ev(13, 30, "WAR_DECLARED", [2, 0]),
        ev(14, 32, "WONDER_BUILT", [0], city="Gyeongju"),
        ev(15, 35, "CITY_RAZED", [2, 1], city="Osaka", details={"captured_first": True}),
        ev(16, 36, "WAR_DECLARED", [9, 2]),
    ]
    score = StatSeries(
        dataset="REPLAYDATASET_SCOREPERTURN",
        kind="per_turn",
        rows=[(p, t, float(v)) for t in range(1, 40) for p, v in ((0, 10 + t), (1, 30 if t < 12 else 5), (2, 20))],
    )
    return EventLog(
        game=GameInfo(turn=40, local_leader="LEADER_SEONDEOK"),
        players=PLAYERS,
        turns_with_saves=[36, 37, 38, 39],
        events=events,
        ongoing_wars=[(0, 2)],
        stats=[score],
    )


def scores() -> dict[str, tuple[int, list[str]]]:
    log = log_fixture()
    return score_events(log.events, log.players, LOOKUPS, protagonist=0)


# -- scoring --------------------------------------------------------------------------------


def test_protagonist_from_local_leader() -> None:
    assert find_protagonist(log_fixture()) == 0


def test_scores_are_bounded_and_explained() -> None:
    for value, reasons in scores().values():
        assert 0 <= value <= 100 and reasons


def test_capital_capture_outranks_founding_and_battles() -> None:
    s = {k: v for k, (v, _) in scores().items()}
    assert s["E0009"] > s["E0004"] > s["E0006"]  # capital captured > ordinary city > a battle
    assert s["E0001"] > s["E0002"]  # same capital founding, but the player's own
    assert s["E0002"] > s["E0004"]  # capital > later city


def test_city_state_wars_and_firsts() -> None:
    s = {k: v for k, (v, _) in scores().items()}
    assert s["E0008"] < s["E0007"]  # city-state declaring on a major counts for less
    assert "+15 first in the world" in scores()["E0011"][1]
    assert s["E0005"] > s["E0006"]  # the game rates a natural wonder above a battle


# -- storylines ---------------------------------------------------------------------------------


def test_war_storylines() -> None:
    story = build_story(log_fixture(), LOOKUPS)
    wars = [s for s in story.storylines if s.kind == "war"]
    korea_japan = next(s for s in wars if s.actors[:2] == [0, 1])
    assert korea_japan.turn_start == 10 and korea_japan.turn_end == 25 and korea_japan.end_known
    assert {"E0007", "E0008", "E0009", "E0012"} <= set(korea_japan.events)  # city-state joined within 2 turns
    egypt_korea = next(s for s in wars if s.actors[:2] == [0, 2])
    assert egypt_korea.turn_end is None  # still at war
    assert "Still at war" in egypt_korea.summary


def test_threads_and_civilization_arcs() -> None:
    story = build_story(log_fixture(), LOOKUPS)
    kinds = {s.kind for s in story.storylines}
    assert {"war", "faith", "wonders", "civilization", "firsts"} <= kinds
    korea = next(s for s in story.storylines if s.kind == "civilization" and s.actors == [0])
    assert korea.title == "Korea under Seondeok"
    assert "captured 1" in korea.summary and "Classical Era: golden" in korea.summary
    japan = next(s for s in story.storylines if s.kind == "civilization" and s.actors == [1])
    assert "lost 2" in japan.summary
    ids = [s.id for s in story.storylines]
    assert ids == [f"S{n:03d}" for n in range(1, len(ids) + 1)]


# -- chapters and facts ----------------------------------------------------------------------------


def test_chapters_follow_eras() -> None:
    log = log_fixture()
    assert era_bounds(log) == [("Ancient Era", 1, 19), ("Classical Era", 20, 39)]
    story = build_story(log, LOOKUPS)
    assert [c.title for c in story.chapters] == ["The Ancient Era", "The Classical Era"]
    first, second = story.chapters
    assert "E0009" in first.key_events and "E0010" in second.key_events
    assert all(first.turn_start <= int(log.events[int(i[1:]) - 1].turn) <= first.turn_end for i in first.key_events)
    # The player's own arc leads the civilization storylines.
    arcs = [sid for sid in first.storylines if next(s for s in story.storylines if s.id == sid).kind == "civilization"]
    assert next(s for s in story.storylines if s.id == arcs[0]).actors == [0]


def test_facts_standings_leader_change_and_cities() -> None:
    story = build_story(log_fixture(), LOOKUPS)
    texts = [f.text for f in story.facts]
    assert "Score at the end of the Ancient Era (turn 19): Korea 29, Egypt 20, Japan 5." in texts
    assert [t for t in texts if "overtook" in t] == ["Korea overtook Japan as the score leader on turn 12."]
    cities = next(f for f in story.facts if f.text.startswith("Cities held at the end of the Classical Era"))
    assert cities.values == {"Korea": 2, "Egypt": 1}
    assert [f.id for f in story.facts] == [f"F{n:04d}" for n in range(1, len(story.facts) + 1)]


def test_city_counts_replay() -> None:
    final = city_counts(log_fixture().events)[-1][1]
    assert (final[0], final[1], final[2]) == (2, 0, 1)
