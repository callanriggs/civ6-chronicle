"""Event detection on small synthetic snapshots."""

from __future__ import annotations

from civ6chronicle.events.detect import detect_events
from civ6chronicle.events.diff import TurnState, diff_events
from civ6chronicle.model import (
    City,
    DiploRelation,
    GameInfo,
    MapData,
    Moment,
    Player,
    SaveSnapshot,
    StatSeries,
    Tile,
    WarDeclaration,
)

W, H = 6, 2  # tiny 12-tile map

PLAYERS = [
    Player(slot=0, kind="major", civilization="CIVILIZATION_KOREA", civilization_name="Korea", alive=True),
    Player(slot=1, kind="major", civilization="CIVILIZATION_JAPAN", civilization_name="Japan", alive=True),
    Player(slot=2, kind="major", civilization="CIVILIZATION_EGYPT", civilization_name="Egypt", alive=True),
    Player(slot=10, kind="city_state", civilization="CIVILIZATION_BRUSSELS", civilization_name="Brussels", alive=True),
]


def counter(name: str, rows: list[tuple[int, int]]) -> StatSeries:
    return StatSeries(dataset=f"REPLAYDATASET_{name}", kind="event_count", rows=[(p, t, 1.0) for p, t in rows])


def city(idx: int, name: str, owner: int, loc: int, tile_owner: int | None = None) -> City:
    return City(
        name=name,
        name_tag=name,
        owner=owner,
        location=loc,
        x=loc % W,
        y=loc // W,
        tile_owner=owner if tile_owner is None else tile_owner,
        register_index=idx,
    )


def snapshot(
    turn: int,
    *,
    owners: list[int | None] | None = None,
    cities: list[City] | None = None,
    diplomacy: dict[tuple[int, int], str] | None = None,
    stats: list[StatSeries] | None = None,
    moments: list[Moment] | None = None,
    wars: list[WarDeclaration] | None = None,
    players: list[Player] | None = None,
) -> SaveSnapshot:
    owners = owners or [None] * (W * H)
    return SaveSnapshot(
        source_file=f"AutoSave_{turn:04d}.Civ6Save",
        game=GameInfo(turn=turn),
        players=players or PLAYERS,
        map=MapData(width=W, height=H, tiles=[Tile(index=i, x=i % W, y=i // W, owner=o) for i, o in enumerate(owners)]),
        cities=cities or [],
        diplomacy=[DiploRelation(player=a, other=b, state=s) for (a, b), s in (diplomacy or {}).items()],
        stats=stats or [],
        moments=moments or [],
        wars=wars or [],
    )


def by_type(log, type_: str):
    return [e for e in log.events if e.type == type_]


# -- single save: history ---------------------------------------------------------------


def history_snapshot() -> SaveSnapshot:
    """Korea founds Seoul (T1), Japan founds Kyoto (T1) and Osaka (T20).
    Korea captures Kyoto on T50 and captures-and-razes Osaka on T60."""
    return snapshot(
        100,
        owners=[0, 0, 0, 0, 0, 0, 2, 2, None, None, None, None],
        cities=[
            city(0, "Seoul", 0, 0),
            city(1, "Kyoto", 1, 3, tile_owner=0),
            city(2, "Osaka", 1, 5, tile_owner=0),
            city(3, "Kyoto", 0, 3),
        ],
        stats=[
            counter("TOTALCITIESBUILT", [(0, 1), (1, 1), (1, 20)]),
            counter("TOTALCITIESCAPTURED", [(0, 50), (0, 60)]),
            counter("TOTALCITIESLOST", [(1, 50), (1, 60)]),
            counter("TOTALCITIESDESTROYED", [(1, 60)]),
            counter("TOTALWONDERSBUILT", [(2, 40)]),
            counter("TOTALRELIGIONSFOUNDED", [(1, 30)]),
        ],
        moments=[
            Moment(
                id=7,
                type="MOMENT_BUILDING_CONSTRUCTED_GAME_ERA_WONDER",
                turn=40,
                player=2,
                x=0,
                y=1,
                city_name="Thebes",
            ),
            Moment(id=8, type="MOMENT_RELIGION_FOUNDED_FIRST_IN_WORLD", turn=30, player=1),
            Moment(id=9, type="MOMENT_GAME_ERA_STARTED_WITH_GOLDEN_AGE", turn=45, player=0),
            Moment(id=10, type="MOMENT_GAME_ERA_STARTED_WITH_NORMAL_AGE", turn=45, player=1),
            Moment(id=11, type="MOMENT_BATTLE_FOUGHT", name="Battle Fought", turn=49, player=0),
        ],
        wars=[WarDeclaration(turn=48, attacker=0, defender=1)],
    )


def test_cities_founded_with_counter_turns() -> None:
    log = detect_events(history_snapshot(), [])
    founded = {(e.city, e.turn) for e in by_type(log, "CITY_FOUNDED")}
    assert founded == {("Seoul", 1), ("Kyoto", 1), ("Osaka", 20)}
    assert all(e.turn_range is None for e in by_type(log, "CITY_FOUNDED"))


def test_capture_and_razing() -> None:
    log = detect_events(history_snapshot(), [])
    (capture,) = by_type(log, "CITY_CAPTURED")
    assert (capture.city, capture.turn, capture.actors) == ("Kyoto", 50, [0, 1])
    (razed,) = by_type(log, "CITY_RAZED")
    assert (razed.city, razed.turn, razed.actors) == ("Osaka", 60, [0, 1])
    assert razed.details["captured_first"] is True
    assert any("TOTALCITIESDESTROYED" in s for s in razed.sources)


def test_counters_merge_with_moments() -> None:
    log = detect_events(history_snapshot(), [])
    (wonder,) = by_type(log, "WONDER_BUILT")
    assert wonder.city == "Thebes" and len(wonder.sources) == 2
    (religion,) = by_type(log, "RELIGION_FOUNDED")
    assert religion.details["first_in_world"] is True
    # Moments used by other events are not repeated as generic moments.
    assert [e.details["moment_type"] for e in by_type(log, "MOMENT")] == ["MOMENT_BATTLE_FOUGHT"]


def test_era_and_war() -> None:
    log = detect_events(history_snapshot(), [])
    (era,) = by_type(log, "ERA_STARTED")
    assert era.details["era"] == "Classical Era" and era.details["ages"] == {"0": "golden", "1": "normal"}
    (war,) = by_type(log, "WAR_DECLARED")
    assert war.actors == [0, 1] and war.summary == "Korea declared war on Japan."


def test_ids_are_chronological_and_unique() -> None:
    log = detect_events(history_snapshot(), [])
    assert [e.id for e in log.events] == [f"E{n:04d}" for n in range(1, len(log.events) + 1)]
    assert [e.turn for e in log.events] == sorted(e.turn for e in log.events)
    assert len({e.key for e in log.events}) == len(log.events)
    assert all(e.sources and e.summary for e in log.events)


def test_detection_is_deterministic() -> None:
    a = detect_events(history_snapshot(), []).model_dump()
    b = detect_events(history_snapshot(), []).model_dump()
    assert a == b


def test_refounded_site_and_transfer() -> None:
    snap = snapshot(
        100,
        cities=[
            city(0, "Geelong", 2, 1, tile_owner=2),
            city(1, "Ahmadabad", 1, 4),
            city(2, "Perth", 2, 1),
            city(3, "Ahmadabad", 0, 4),
        ],
        stats=[counter("TOTALCITIESBUILT", [(2, 10), (1, 15), (2, 70)])],
    )
    log = detect_events(snap, [])
    founded = {(e.city, e.turn) for e in by_type(log, "CITY_FOUNDED")}
    assert founded == {("Geelong", 10), ("Ahmadabad", 15), ("Perth", 70)}
    (lost,) = by_type(log, "CITY_RAZED")
    assert lost.city == "Geelong" and lost.turn_range == (10, 70)
    (transfer,) = by_type(log, "CITY_TRANSFERRED")
    assert transfer.actors == [0, 1] and transfer.turn_range == (70, 99)


# -- comparing saves ------------------------------------------------------------------------


def test_diff_peace_alliance_denounce() -> None:
    a = TurnState.from_snapshot(snapshot(10, diplomacy={(0, 1): "WAR", (1, 0): "WAR", (0, 2): "NEUTRAL"}))
    b = TurnState.from_snapshot(snapshot(11, diplomacy={(0, 1): "NEUTRAL", (0, 2): "ALLIED", (2, 1): "DENOUNCED"}))
    found = {(e.type, tuple(e.actors), e.turn, e.turn_range) for e in diff_events(a, b)}
    assert found == {
        ("PEACE_MADE", (0, 1), 10, None),
        ("ALLIANCE_FORMED", (0, 2), 10, None),
        ("DENOUNCED", (2, 1), 10, None),
    }


def test_diff_suzerain_and_gap_range() -> None:
    a = TurnState.from_snapshot(snapshot(10, diplomacy={(0, 10): "MAX_INFLUENCE"}))
    b = TurnState.from_snapshot(snapshot(14, diplomacy={(1, 10): "MAX_INFLUENCE"}))
    (ev,) = diff_events(a, b)
    assert ev.type == "SUZERAIN_CHANGED" and ev.details == {"city_state": 10, "new": 1, "old": 0}
    assert ev.turn_range == (10, 13)


def test_diff_territory_and_elimination() -> None:
    before = [1, 1, 1, 1, 0, 0, None, None, None, None, None, None]
    after = [0, 0, 0, 0, 0, 0, None, None, None, None, None, None]
    gone = [p.model_copy(update={"alive": p.slot != 1}) for p in PLAYERS]
    a = TurnState.from_snapshot(snapshot(10, owners=before))
    b = TurnState.from_snapshot(snapshot(11, owners=after, players=gone))
    found = {(e.type, tuple(e.actors)) for e in diff_events(a, b)}
    assert found == {("TERRITORY_CHANGED", (0, 1)), ("PLAYER_ELIMINATED", (1,))}


def test_small_border_changes_are_ignored() -> None:
    before = [1, 1] + [None] * 10
    after = [0, 0] + [None] * 10
    a, b = TurnState.from_snapshot(snapshot(10, owners=before)), TurnState.from_snapshot(snapshot(11, owners=after))
    assert diff_events(a, b) == []


def test_register_window_narrows_city_turn() -> None:
    """A transfer with no counter gets its exact turn from when the record appeared."""
    early = [city(0, "Ahmadabad", 1, 4)]
    late = [*early, city(1, "Ahmadabad", 0, 4)]
    states = [TurnState.from_snapshot(snapshot(t, cities=early)) for t in (20, 21)]
    states.append(TurnState.from_snapshot(snapshot(22, cities=late)))
    log = detect_events(snapshot(22, cities=late), states)
    (transfer,) = by_type(log, "CITY_TRANSFERRED")
    assert transfer.turn == 21 and transfer.turn_range is None


def test_diff_war_already_recorded_is_not_duplicated() -> None:
    wars = [WarDeclaration(turn=10, attacker=0, defender=1)]
    s1 = snapshot(10, diplomacy={(0, 1): "NEUTRAL"})
    s2 = snapshot(11, diplomacy={(0, 1): "WAR"}, wars=wars)
    log = detect_events(s2, [TurnState.from_snapshot(s1), TurnState.from_snapshot(s2)])
    (war,) = by_type(log, "WAR_DECLARED")
    assert "direction_unknown" not in war.details
    assert log.ongoing_wars == [(0, 1)]


def test_unsettled_player_is_not_eliminated() -> None:
    """A civilization still at sea (no land, no city ever) is not eliminated; one that lost its cities is."""
    players = [
        *PLAYERS,
        Player(slot=3, kind="major", civilization_name="Maori", alive=False),
        Player(slot=4, kind="major", civilization_name="Aztec", alive=False),
    ]
    snap = snapshot(30, players=players, stats=[counter("TOTALCITIESBUILT", [(4, 1)])])
    eliminated = [e.actors for e in by_type(detect_events(snap, []), "PLAYER_ELIMINATED")]
    assert eliminated == [[4]]


def test_elimination_from_score_history() -> None:
    """A player whose per-turn score stops early was eliminated, even without ever founding a city."""
    players = [*PLAYERS, Player(slot=3, kind="major", civilization_name="Maori", alive=False)]
    score = StatSeries(
        dataset="REPLAYDATASET_SCOREPERTURN",
        kind="per_turn",
        rows=[(p, t, 5.0) for p in (0, 1, 2) for t in range(1, 30)] + [(3, t, 2.0) for t in range(1, 8)],
    )
    log = detect_events(snapshot(30, players=players, stats=[score]), [])
    (ev,) = by_type(log, "PLAYER_ELIMINATED")
    assert ev.actors == [3] and ev.turn == 8 and ev.turn_range is None
    assert ev.summary == "Maori was eliminated before founding a single city."


def test_moments_name_what_was_built_earned_and_founded() -> None:
    snap = history_snapshot()
    named = {
        7: {"BUILDING": "BUILDING_STONEHENGE"},
        8: {"RELIGION": "RELIGION_BUDDHISM", "GREAT_PERSON_INDIVIDUAL": "GREAT_PERSON_INDIVIDUAL_SIDDHARTHA_GAUTAMA"},
    }
    snap = snap.model_copy(
        update={
            "moments": [m.model_copy(update={"subjects": named.get(m.id, {})}) for m in snap.moments]
            + [
                Moment(
                    id=12,
                    type="MOMENT_GREAT_PERSON_CREATED_GAME_ERA",
                    turn=46,
                    player=0,
                    subjects={"GREAT_PERSON_INDIVIDUAL": "GREAT_PERSON_INDIVIDUAL_EUCLID"},
                ),
                Moment(
                    id=13,
                    type="MOMENT_FIND_NATURAL_WONDER",
                    name="Discovery of a Natural Wonder",
                    turn=47,
                    player=1,
                    subjects={"FEATURE": "FEATURE_ULURU"},
                ),
            ]
        }
    )
    log = detect_events(snap, [])
    summaries = {e.type: e.summary for e in log.events if e.type != "MOMENT"}
    assert summaries["WONDER_BUILT"] == "Egypt completed Stonehenge in Thebes."
    assert summaries["RELIGION_FOUNDED"] == (
        "Japan founded Buddhism through Siddhartha Gautama, the first in the world."
    )
    assert summaries["GREAT_PERSON_EARNED"] == "Korea earned Euclid, a Great Scientist."
    (wonder,) = by_type(log, "WONDER_BUILT")
    assert wonder.details["wonder"] == "Stonehenge"
    found = next(e for e in by_type(log, "MOMENT") if e.details["moment_type"] == "MOMENT_FIND_NATURAL_WONDER")
    assert found.summary == "Japan: Discovery of a Natural Wonder (Uluru)."
    assert found.details["natural_wonder"] == "Uluru"


def test_city_state_city_first_seen_after_capture_is_a_capture() -> None:
    # City-states' cities are not in the register: Brussels first appears as Korea's record.
    players = [*PLAYERS[:3], PLAYERS[3].model_copy(update={"alive": False})]
    snap = snapshot(
        40,
        players=players,
        owners=[0, None, None, None, None, None, None, 0, None, None, None, None],
        cities=[city(0, "Seoul", 0, 0), city(1, "Brussels", 0, 7)],
        stats=[
            counter("TOTALCITIESBUILT", [(0, 1)]),
            counter("TOTALCITIESCAPTURED", [(0, 30)]),
            counter("TOTALCITIESLOST", [(10, 30)]),
        ],
    )
    log = detect_events(snap, [])
    assert [e.city for e in by_type(log, "CITY_FOUNDED")] == ["Seoul"]
    (capture,) = by_type(log, "CITY_CAPTURED")
    assert (capture.city, capture.turn, capture.actors) == ("Brussels", 30, [0, 10])
    assert capture.summary == "Korea captured Brussels, the city of the city-state of Brussels."
