import pytest

from civ6chronicle.lookups import humanize
from civ6chronicle.save.cities import read_cities
from civ6chronicle.save.container import SaveContainer
from civ6chronicle.save.diplomacy import read_diplomacy, read_wars
from civ6chronicle.save.moments import check_subjects, read_moments
from civ6chronicle.save.players import current_turn, read_players, read_turn_table
from civ6chronicle.save.summary import read_stats
from civ6chronicle.save.tiles import TileReader

from . import builders as b

# -- lookups ----------------------------------------------------------------


def test_lookups_resolve_signed_and_unsigned_hashes():
    lk = b.lookups()
    assert lk.type_of(b.GRASS) == "TERRAIN_GRASS"
    assert lk.type_of(b.GRASS - 2**32) == "TERRAIN_GRASS"  # the game DB stores hashes signed
    assert lk.name("TERRAIN_GRASS") == "Grassland"
    assert lk.name("TERRAIN_PLAINS") == "Plains"  # falls back to a tidied type name
    assert lk.city_name("LOC_CITY_NAME_KYOTO") == "Kyoto"
    assert lk.city_name("LOC_CITY_NAME_NEW_EDO") == "New Edo"
    assert lk.city_name("My Custom Town") == "My Custom Town"


def test_humanize():
    assert humanize("CIVILIZATION_HONG_KONG") == "Hong Kong"
    assert humanize("LEADER_MINOR_CIV_GENEVA") == "Geneva"


# -- players and turn ---------------------------------------------------------


def test_turn_is_highest_completed_turn_plus_one():
    body = b.turn_table({0: 41, 1: 41, 2: 12, 63: 41})
    table = read_turn_table(body)
    assert table[2] == 12 and table[3] == -1
    assert current_turn(table) == 42


def test_players_join_header_blocks_to_active_slots():
    header = (
        b.h_player(5, "CIVILIZATION_GENEVA", "LEADER_MINOR_CIV_GENEVA")  # offered but unused slot
        + b.h_player(1, "CIVILIZATION_KOREA", "LEADER_SEONDEOK")
        + b.h_player(0, "CIVILIZATION_JAPAN", "LEADER_HOJO")
        + b.h_player(2, "CIVILIZATION_KUMASI", "LEADER_MINOR_CIV_KUMASI")
    )
    body = b.turn_table({0: 9, 1: 9, 2: 9, 62: 9, 63: 9})
    save = SaveContainer.from_bytes(b.save_file(header, body))
    players = {p.slot: p for p in read_players(save, b.lookups())}

    assert sorted(players) == [0, 1, 2, 62, 63]
    assert players[0].civilization == "CIVILIZATION_JAPAN" and players[0].kind == "major"
    assert players[1].leader == "LEADER_SEONDEOK"
    assert players[2].kind == "city_state" and players[2].civilization_name == "Kumasi"
    assert players[62].kind == "free_cities" and players[63].kind == "barbarian"


# -- tiles --------------------------------------------------------------------


def test_tiles_owner_and_variable_lengths():
    tiles = [
        b.tile(b.GRASS, owner=3),
        b.tile(b.PLAINS, improvement=b.SKI_RESORT, extra=20),  # unannounced 20 extra bytes
        b.tile(b.OCEAN, feature=b.WOODS),
        b.tile(b.GRASS, improvement=b.GOODY_HUT, owner=255),  # 255 = flooded / no owner
    ]
    body = b"junk" * 10 + b.map_section(tiles)
    reader = TileReader(b.lookups())
    data = reader.read(body, (2, 2))

    assert (data.width, data.height) == (2, 2)
    t = data.tiles
    assert [x.terrain for x in t] == ["TERRAIN_GRASS", "TERRAIN_PLAINS", "TERRAIN_OCEAN", "TERRAIN_GRASS"]
    assert t[0].owner == 3 and t[1].owner is None and t[3].owner is None
    assert t[1].improvement == "IMPROVEMENT_SKI_RESORT"
    assert t[2].feature == "FEATURE_FOREST"
    assert (t[3].x, t[3].y) == (1, 1)
    assert t[0].appeal == -2
    assert reader.warnings == []


def test_tiles_resync_after_unknown_extra_bytes():
    tiles = [b.tile(b.GRASS, extra=7), b.tile(b.PLAINS)]  # 7 unexplained bytes
    reader = TileReader(b.lookups())
    data = reader.read(b.map_section(tiles), (2, 1))
    assert [x.terrain for x in data.tiles] == ["TERRAIN_GRASS", "TERRAIN_PLAINS"]
    assert any("resync" in w for w in reader.warnings)


# -- cities -------------------------------------------------------------------


def test_cities_read_with_tile_owner_cross_check():
    tiles = [b.tile(b.GRASS, owner=0), b.tile(b.GRASS), b.tile(b.GRASS), b.tile(b.GRASS, owner=1)]
    body = b.map_section(tiles) + b.city("LOC_CITY_NAME_KYOTO", 0, 0) + b.city("Port Royal", 0, 3, order=1)
    lk = b.lookups()
    map_data = TileReader(lk).read(body, (2, 2))
    cities = read_cities(body, lk, map_data)

    assert [c.name for c in cities] == ["Kyoto", "Port Royal"]
    assert cities[0].tile_owner == 0
    assert cities[1].owner == 0 and cities[1].tile_owner == 1  # captured: register and map disagree
    assert (cities[1].x, cities[1].y, cities[1].civ_city_index) == (1, 1, 1)


# -- diplomacy and wars -------------------------------------------------------


def test_diplomacy_uses_per_player_runs_and_ignores_stray_records():
    stray = b.diplo(0, 1, "DECLARED_FRIEND") + b"\0" * 50  # e.g. inside a deal; must not win
    run0 = b"".join(
        b.diplo(0, o, s) for o, s in [(1, "WAR"), (2, "NEUTRAL"), (3, "ALLIED"), (4, "AWARE"), (5, "AWARE")]
    )
    run1 = b"".join(b.diplo(1, o, "WAR" if o == 0 else "NEUTRAL") for o in [0, 2, 3, 4, 5])
    rel = {(r.player, r.other): r.state for r in read_diplomacy(stray + run0 + run1, players={0, 1, 2, 3, 4})}

    assert rel[(0, 1)] == "WAR"
    assert rel[(1, 0)] == "WAR"
    assert rel[(0, 3)] == "ALLIED"
    assert (0, 5) not in rel  # slot 5 not in the game


def test_wars_are_deduplicated_and_sorted():
    body = b.war(30, 1, 2) + b"x" * 10 + b.war(12, 0, 3) + b.war(30, 1, 2) + b.war(999, 0, 1)
    wars = read_wars(body, current_turn=100)
    assert [(w.turn, w.attacker, w.defender) for w in wars] == [(12, 0, 3), (30, 1, 2)]


# -- stats ----------------------------------------------------------------------


def test_stats_parse_fixed_point_rows():
    body = b"pad" + b.summary(
        [
            ("REPLAYDATASET_SCOREPERTURN", 1, [(0, 1, 512), (1, 1, 768), (0, 2, 1024)]),
            ("REPLAYDATASET_TOTALWONDERSBUILT", 2, [(1, 2, 256)]),
            ("REPLAYDATASET_TOTALWARSWON", 2, []),
        ]
    )
    stats = {s.dataset: s for s in read_stats(body, current_turn=3)}

    score = stats["REPLAYDATASET_SCOREPERTURN"]
    assert score.kind == "per_turn" and score.rows == [(0, 1, 2.0), (1, 1, 3.0), (0, 2, 4.0)]
    assert stats["REPLAYDATASET_TOTALWONDERSBUILT"].kind == "event_count"
    assert stats["REPLAYDATASET_TOTALWONDERSBUILT"].rows == [(1, 2, 1.0)]
    assert stats["REPLAYDATASET_TOTALWARSWON"].rows == []


def test_stats_reject_rows_from_the_future():
    body = b.summary([("REPLAYDATASET_SCOREPERTURN", 1, [(0, 50, 256)])])
    with pytest.raises(ValueError):
        read_stats(body, current_turn=10)


# -- moments --------------------------------------------------------------------


def test_moments_with_location_city_and_filtering():
    body = (
        b.moment(b.MOMENT_RELIGION, turn=5, player=1, moment_id=1)
        + b.moment(b.MOMENT_WONDER, turn=9, player=0, moment_id=2, x=1, y=1, city_tag="LOC_CITY_NAME_KYOTO")
        + b.moment(b.MOMENT_WONDER, turn=9, player=0, moment_id=2, x=1, y=1)  # duplicate id
        + b.moment(b.MOMENT_WONDER, turn=500, player=0, moment_id=3)  # turn in the future: not a moment
    )
    moments = read_moments(body, b.lookups(), current_turn=20, map_size=(2, 2))

    assert [(m.id, m.type, m.turn, m.player) for m in moments] == [
        (1, "MOMENT_RELIGION_FOUNDED", 5, 1),
        (2, "MOMENT_BUILDING_CONSTRUCTED_GAME_ERA_WONDER", 9, 0),
    ]
    assert moments[0].name == "Religion Founded" and moments[0].x is None and moments[0].city_name is None
    assert (moments[1].x, moments[1].y, moments[1].city_name) == (1, 1, "Kyoto")


def test_moment_parameters_decode_row_numbers():
    body = b.moment(
        b.MOMENT_RELIGION, turn=5, player=1, moment_id=1, data=[(b.DATA_RELIGION, 1), (b.DATA_PERSON, 1)]
    ) + b.moment(
        b.MOMENT_WONDER, turn=9, player=0, moment_id=2, city_tag="LOC_CITY_NAME_KYOTO", data=[(b.DATA_BUILDING, 1)]
    )
    lookups = b.lookups()
    moments = read_moments(body, lookups, current_turn=20, map_size=(2, 2))

    assert moments[0].data == {"RELIGION": 1, "GREAT_PERSON_INDIVIDUAL": 1}
    assert moments[0].subjects == {
        "RELIGION": "RELIGION_BUDDHISM",
        "GREAT_PERSON_INDIVIDUAL": "GREAT_PERSON_INDIVIDUAL_ZOROASTER",
    }
    assert moments[1].subjects == {"BUILDING": "BUILDING_PYRAMIDS"} and moments[1].city_name == "Kyoto"
    assert check_subjects(moments, lookups) is None


def test_moment_parameters_with_an_unknown_key_are_dropped():
    body = b.moment(b.MOMENT_WONDER, turn=9, player=0, moment_id=2, data=[(b.DATA_BUILDING, 1), (0x12345678, 3)])
    moments = read_moments(body, b.lookups(), current_turn=20, map_size=(2, 2))
    assert moments[0].data == {} and moments[0].subjects == {}


@pytest.mark.parametrize(
    ("type_hash", "data", "problem"),
    [
        (b.MOMENT_WONDER, [(b.DATA_BUILDING, 0)], "BUILDING_MONUMENT"),  # a wonder moment naming a non-wonder
        (b.MOMENT_RELIGION, [(b.DATA_RELIGION, 1), (b.DATA_PERSON, 0)], "EUCLID"),  # founded by a scientist
    ],
)
def test_subjects_from_other_game_rules_are_caught(type_hash, data, problem):
    body = b.moment(type_hash, turn=9, player=0, moment_id=2, data=data)
    lookups = b.lookups()
    moments = read_moments(body, lookups, current_turn=20, map_size=(2, 2))
    assert problem in (check_subjects(moments, lookups) or "")
