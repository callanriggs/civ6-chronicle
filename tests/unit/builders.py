"""Build tiny synthetic save structures for unit tests (no real save data)."""

from __future__ import annotations

import struct

from civ6chronicle.lookups import Lookups
from civ6chronicle.save.container import (
    KEY_CIV_ADJECTIVE,
    KEY_CIV_TYPE,
    KEY_LEADER_TYPE,
    KEY_PLAYER_SLOT,
    MAGIC,
    TYPE_INT,
    TYPE_STRING,
    TYPE_UTF16,
    compress_body,
)
from civ6chronicle.save.players import TURN_TABLE_KEY

# Fake type hashes used across tests.
GRASS, PLAINS, OCEAN = 0x83E7C630, 0xFBE6865E, 0x47C909DD
WOODS = 0x0A220944
SKI_RESORT = 0x7F41B51E
GOODY_HUT = 0x557ACD68
MOMENT_RELIGION, MOMENT_WONDER = 0x11111111, 0x22222222
DATA_BUILDING, DATA_PERSON, DATA_RELIGION = 0x33333333, 0x44444444, 0x55555555


def lookups() -> Lookups:
    return Lookups(
        {
            "types": {
                str(GRASS): ["TERRAIN_GRASS", "KIND_TERRAIN"],
                str(PLAINS): ["TERRAIN_PLAINS", "KIND_TERRAIN"],
                str(OCEAN): ["TERRAIN_OCEAN", "KIND_TERRAIN"],
                str(WOODS): ["FEATURE_FOREST", "KIND_FEATURE"],
                str(SKI_RESORT): ["IMPROVEMENT_SKI_RESORT", "KIND_IMPROVEMENT"],
                str(GOODY_HUT): ["IMPROVEMENT_GOODY_HUT", "KIND_IMPROVEMENT"],
                str(MOMENT_RELIGION): ["MOMENT_RELIGION_FOUNDED", "KIND_MOMENT"],
                str(MOMENT_WONDER): ["MOMENT_BUILDING_CONSTRUCTED_GAME_ERA_WONDER", "KIND_MOMENT"],
                str(DATA_BUILDING): ["MOMENT_DATA_BUILDING", "KIND_MOMENT_DATA"],
                str(DATA_PERSON): ["MOMENT_DATA_GREAT_PERSON_INDIVIDUAL", "KIND_MOMENT_DATA"],
                str(DATA_RELIGION): ["MOMENT_DATA_RELIGION", "KIND_MOMENT_DATA"],
            },
            "rows": {
                "BUILDING": ["BUILDING_MONUMENT", "BUILDING_PYRAMIDS"],
                "GREAT_PERSON_INDIVIDUAL": ["GREAT_PERSON_INDIVIDUAL_EUCLID", "GREAT_PERSON_INDIVIDUAL_ZOROASTER"],
                "RELIGION": ["RELIGION_PANTHEON", "RELIGION_BUDDHISM"],
            },
            "wonders": ["BUILDING_PYRAMIDS"],
            "great_person_classes": {
                "GREAT_PERSON_INDIVIDUAL_EUCLID": "GREAT_PERSON_CLASS_SCIENTIST",
                "GREAT_PERSON_INDIVIDUAL_ZOROASTER": "GREAT_PERSON_CLASS_PROPHET",
            },
            "names": {"TERRAIN_GRASS": "Grassland", "MOMENT_RELIGION_FOUNDED": "Religion Founded"},
            "city_names": {"LOC_CITY_NAME_KYOTO": "Kyoto"},
            "map_sizes": {"MAPSIZE_TEST": [2, 2]},
        }
    )


# -- header entries ---------------------------------------------------------


def h_string(key: int, text: str) -> bytes:
    data = text.encode() + b"\0"
    return struct.pack("<IIHBBI", key, TYPE_STRING, len(data), 0, 0x21, 1) + data


def h_utf16(key: int, text: str) -> bytes:
    data = text.encode("utf-16-le")
    return struct.pack("<IIHBBI", key, TYPE_UTF16, len(text), 0, 0x21, 1) + data


def h_int(key: int, value: int) -> bytes:
    return struct.pack("<IIQi", key, TYPE_INT, 0, value)


def h_player(slot: int, civ: str, leader: str) -> bytes:
    return (
        h_int(KEY_PLAYER_SLOT, slot)
        + h_string(KEY_CIV_ADJECTIVE, f"LOC_{civ}_ADJECTIVE")
        + h_string(KEY_CIV_TYPE, civ)
        + h_string(KEY_LEADER_TYPE, leader)
    )


# -- body sections ----------------------------------------------------------


def turn_table(values: dict[int, int]) -> bytes:
    """Body prefix with the per-slot turn table (unset slots = -1)."""
    table = [values.get(i, -1) for i in range(64)]
    return b"\x05\x00\x00\x00" + b"\0" * 32 + struct.pack("<III", TURN_TABLE_KEY, 1, 2) + struct.pack("<64i", *table)


def save_file(header: bytes, body: bytes) -> bytes:
    return MAGIC + b"\x01\x00\x00\x00" + b"\x22\x00\x00\x00" + header + b"MOD_TITLE" + b"\0" * 7 + compress_body(body)


def tile(
    terrain: int, feature: int = 0xFFFFFFFF, improvement: int = 0xFFFFFFFF, owner: int | None = None, extra: int = 0
) -> bytes:
    rec = bytearray(55)
    struct.pack_into("<II", rec, 12, terrain, feature)
    struct.pack_into("<I", rec, 27, 0xFFFFFFFF)
    struct.pack_into("<I", rec, 33, improvement)
    struct.pack_into("<h", rec, 40, -2)
    tail = bytearray(extra)
    if owner is not None:
        rec[49] = 64
        owner_block = bytearray(17)
        owner_block[-5] = owner
        tail += owner_block
    return bytes(rec + tail)


def map_section(tiles: list[bytes]) -> bytes:
    return b"\x0e\x00\x00\x00\x0f\x00\x00\x00\x06\x00\x00\x00" + struct.pack("<i", len(tiles)) + b"".join(tiles)


def city(tag: str, owner: int, location: int, order: int = 0) -> bytes:
    name = tag.encode()
    return (
        b"\x04\x00\x00\x00City"
        + struct.pack("<I", len(name))
        + name
        + struct.pack("<HHHHH", owner, 0, order, 0, location)
        + b"\0" * 14
    )


def diplo(player: int, other: int, state: str) -> bytes:
    text = f"DIPLO_STATE_{state}".encode()
    return struct.pack("<IIII", 5, player, other, len(text)) + text + b"\0" * 8


def war(turn: int, attacker: int, defender: int) -> bytes:
    return b"\xac\x1e\xdf\xeb" * 2 + struct.pack("<IIII", turn, attacker, 0, defender)


def summary(datasets: list[tuple[str, int, list[tuple[int, int, int]]]]) -> bytes:
    out = b"\x0c\x00\x00\x00GAME_SUMMARY" + struct.pack("<II", 3, len(datasets))
    for name, kind, rows in datasets:
        label = f"LOC_{name}".encode()
        out += struct.pack("<I", len(name)) + name.encode() + struct.pack("<I", len(label)) + label
        out += struct.pack("<IBI", 0, 1, kind) + struct.pack("<I", len(rows))
        out += b"".join(struct.pack("<iii", p, t, v) for p, t, v in rows)
    return out


def moment(
    type_hash: int,
    turn: int,
    player: int,
    moment_id: int,
    x: int = -9999,
    y: int = -9999,
    city_tag: str | None = None,
    data: tuple[tuple[int, int], ...] | list[tuple[int, int]] = (),
) -> bytes:
    """Fixed block, one unknown byte, a parameter count and (key, value) pairs, then the city name."""
    params = b"\x00" + struct.pack("<I", len(data)) + b"".join(struct.pack("<Ii", k, v) for k, v in data)
    params += b"\x00" * 3
    if city_tag:
        params += struct.pack("<I", len(city_tag)) + city_tag.encode()
    return b"\xaa" * 12 + struct.pack("<IiiiiiI", type_hash, turn, x, y, player, moment_id, 0) + params
