"""Map tiles: terrain, features, resources, improvements and ownership (borders).

The tile array follows a marker in the main block and starts with a tile count.
Each tile is a 55-byte record followed by optional extra data whose length
depends on flags in the record::

    +12 u32 terrain hash          +16 u32 feature hash (0xFFFFFFFF = none)
    +27 u32 resource hash         +33 u32 improvement hash
    +40 i16 appeal                +49 u8  ownership flags (>= 64: 17-byte owner block)
    +51 u32 overlay count (1/2/3 -> 24/44/64 extra bytes)

The owner slot is the 5th byte from the end of the tile (255 = flooded, unowned).
Some tiles (ski resorts, tunnels, Galapagos, Pamukkale, barricades) carry 20
more bytes that no flag announces. We check each guess by testing that the
*next* tile starts with a valid terrain and feature hash; if not, we try the
alternatives and finally resync by searching for the next valid terrain.

Credit: record layout and length rules from Civ6EGRM (SamuelH91, MIT).
"""

from __future__ import annotations

from ..lookups import Lookups
from ..model import MapData, Tile
from .binary import i32, u8, u16, u32

TILE_BASE = 55
NO_VALUE = 0xFFFFFFFF
FLOODED = 255

MAP_MARKERS = (
    b"\x0e\x00\x00\x00\x0f\x00\x00\x00\x06\x00\x00\x00",
    b"\x16\x00\x00\x00\x17\x00\x00\x00\x06\x00\x00\x00",
    b"\x00\x00\xff\xff\xff\xff\xff\xff\xff\xff\x06\x00\x00\x00",
)

# Map sizes by tile count, including the YnAMP mod's sizes (from Civ6EGRM).
SIZES_BY_TILES = {
    1144: (44, 26),
    2280: (60, 38),
    3404: (74, 46),
    3696: (84, 44),
    4536: (84, 54),
    4800: (96, 50),
    5760: (96, 60),
    5767: (79, 73),
    6048: (108, 56),
    6656: (104, 64),
    6996: (106, 66),
    7344: (108, 68),
    7440: (120, 62),
    10360: (140, 74),
    16920: (180, 94),
    20800: (200, 104),
    26680: (230, 116),
}

BARRICADE = 1765528555  # improvement hash seen by Civ6EGRM; not in the base game's Types table
EXTRA_20_IMPROVEMENTS = ("IMPROVEMENT_SKI_RESORT", "IMPROVEMENT_MOUNTAIN_TUNNEL")
EXTRA_20_FEATURES = ("FEATURE_GALAPAGOS", "FEATURE_PAMUKKALE")


class TileReader:
    def __init__(self, lookups: Lookups) -> None:
        self.lookups = lookups
        self.terrains = lookups.hashes_of_kind("KIND_TERRAIN")
        self.features = lookups.hashes_of_kind("KIND_FEATURE") | {NO_VALUE}
        self.extra_improvements = {lookups.hash_of(t) for t in EXTRA_20_IMPROVEMENTS} - {None} | {BARRICADE}
        self.extra_features = {lookups.hash_of(t) for t in EXTRA_20_FEATURES} - {None}
        self.warnings: list[str] = []

    def find_start(self, body: bytes) -> tuple[int, int]:
        """Return (offset of first tile, tile count)."""
        for marker in MAP_MARKERS:
            pos = body.find(marker)
            if pos >= 0:
                count = i32(body, pos + len(marker))
                start = pos + len(marker) + 4
                if 0 < count < 100_000 and self.valid_tile_at(body, start):
                    return start, count
        raise ValueError("map tile array not found")

    def valid_tile_at(self, body: bytes, pos: int) -> bool:
        if pos + TILE_BASE > len(body):
            return False
        return u32(body, pos + 12) in self.terrains and u32(body, pos + 16) in self.features

    def tile_length(self, body: bytes, pos: int, is_last: bool) -> int:
        flags = u8(body, pos + 49)
        overlays = u32(body, pos + 51)
        length = TILE_BASE + {1: 24, 2: 44, 3: 64}.get(overlays, 0) + (17 if flags >= 64 else 0)
        if is_last:
            return length

        improvement = u32(body, pos + 33)
        feature = u32(body, pos + 16)
        candidates = [length, length + 20]
        if improvement in self.extra_improvements or feature in self.extra_features:
            candidates = [length + 20, length]
        for candidate in candidates:
            if self.valid_tile_at(body, pos + candidate):
                return candidate

        # Resync: nearest following offset where a valid tile begins.
        for offset in range(pos + TILE_BASE, min(pos + 400, len(body) - TILE_BASE + 1)):
            if self.valid_tile_at(body, offset):
                self.warnings.append(f"tile resync at body offset {pos}: length {offset - pos} (expected {length})")
                return offset - pos
        self.warnings.append(f"tile at body offset {pos}: no valid next tile found")
        return length

    def read(self, body: bytes, map_size: tuple[int, int] | None) -> MapData:
        pos, count = self.find_start(body)
        width, height = (
            map_size if map_size and map_size[0] * map_size[1] == count else SIZES_BY_TILES.get(count, (0, 0))
        )
        if width * height != count:
            self.warnings.append(f"unknown map size for {count} tiles; x/y will be wrong")
            width, height = count, 1

        name = self.lookups.type_of
        tiles = []
        for i in range(count):
            length = self.tile_length(body, pos, is_last=i == count - 1)
            flags = u8(body, pos + 49)
            owner = u8(body, pos + length - 5) if flags >= 64 else None
            resource = u32(body, pos + 27)
            improvement = u32(body, pos + 33)
            feature = u32(body, pos + 16)
            appeal = u16(body, pos + 40)
            tiles.append(
                Tile(
                    index=i,
                    x=i % width,
                    y=i // width,
                    terrain=name(u32(body, pos + 12)),
                    feature=None if feature == NO_VALUE else name(feature),
                    resource=None if resource == NO_VALUE else name(resource),
                    improvement=None if improvement == NO_VALUE else name(improvement),
                    owner=None if owner in (None, FLOODED) else owner,
                    appeal=appeal - 0x10000 if appeal >= 0x8000 else appeal,
                )
            )
            pos += length
        return MapData(width=width, height=height, tiles=tiles)
