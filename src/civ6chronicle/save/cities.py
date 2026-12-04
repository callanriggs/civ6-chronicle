"""City register: every city record in the save.

Each record is tagged with the length-prefixed string ``City``, followed by the
city's name (a ``LOC_CITY_NAME_*`` tag, or the custom name a player typed)::

    04 00 00 00 "City" [u32 name length][name]
    [u16 owner][u16 ?][u16 civ city index][u16 ?][u16 tile index] ...

The register can hold more than one record for the same city (for example
after a capture), so this module reports records as found and leaves
interpretation (founded / captured / razed) to event detection.

Credit: record layout from Civ6EGRM (SamuelH91, MIT).
"""

from __future__ import annotations

from ..lookups import Lookups
from ..model import City, MapData
from .binary import u16, u32

CITY_TAG = b"\x04\x00\x00\x00City"


def read_cities(body: bytes, lookups: Lookups, map_data: MapData | None) -> list[City]:
    cities: list[City] = []
    pos = body.find(CITY_TAG)
    while pos >= 0:
        name_len = u32(body, pos + 8)
        name_start = pos + 12
        if 0 < name_len < 200:
            raw = body[name_start : name_start + name_len].rstrip(b"\0")
            tag = raw.decode("utf-8", "replace")
            fields = name_start + name_len
            location = u16(body, fields + 8)
            tile = None
            if map_data and 0 <= location < len(map_data.tiles):
                tile = map_data.tiles[location]
            cities.append(
                City(
                    name=lookups.city_name(tag),
                    name_tag=tag,
                    owner=u16(body, fields),
                    location=location,
                    x=tile.x if tile else None,
                    y=tile.y if tile else None,
                    tile_owner=tile.owner if tile else None,
                    civ_city_index=u16(body, fields + 4),
                    register_index=len(cities),
                )
            )
        pos = body.find(CITY_TAG, pos + len(CITY_TAG))
    return cities
