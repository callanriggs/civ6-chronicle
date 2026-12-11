"""Typed data extracted from one save file (one turn of one game)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PlayerKind = Literal["major", "city_state", "free_cities", "barbarian"]

FREE_CITIES_SLOT = 62
BARBARIAN_SLOT = 63


class GameInfo(BaseModel):
    turn: int = Field(description="The turn this save was made at (the turn about to be played).")
    game_speed: str | None = None
    map_size: str | None = None
    map_script: str | None = None
    difficulty: str | None = None
    game_version: str | None = None
    save_name: str | None = None
    local_leader: str | None = Field(None, description="Leader type of the human player who saved.")


class Player(BaseModel):
    slot: int = Field(description="Player ID used everywhere else in the save (owners, diplomacy...).")
    kind: PlayerKind
    civilization: str | None = Field(None, description="Type, e.g. CIVILIZATION_JAPAN.")
    civilization_name: str | None = None
    leader: str | None = Field(None, description="Type, e.g. LEADER_HOJO.")
    leader_name: str | None = None
    alive: bool | None = Field(None, description="Owns any tile or city on the map. None if the map was unreadable.")
    tiles_owned: int | None = None
    cities_owned: int | None = None


class Tile(BaseModel):
    index: int
    x: int
    y: int
    terrain: str | None = None
    feature: str | None = None
    resource: str | None = None
    improvement: str | None = None
    owner: int | None = Field(None, description="Owning player slot, or None if unowned.")
    appeal: int | None = None


class MapData(BaseModel):
    width: int
    height: int
    tiles: list[Tile] = Field(default_factory=list)


class City(BaseModel):
    name: str
    name_tag: str = Field(description="Raw name: a LOC_CITY_NAME_* tag, or the custom name typed by the player.")
    owner: int = Field(description="Owner slot as recorded in the city register.")
    location: int = Field(description="Tile index of the city centre.")
    x: int | None = None
    y: int | None = None
    tile_owner: int | None = Field(None, description="Owner of the city-centre tile, a cross-check on `owner`.")
    civ_city_index: int | None = Field(None, description="Order of this city within its owner's cities.")
    register_index: int | None = Field(None, description="Order of this record in the save's city register.")


class DiploRelation(BaseModel):
    player: int
    other: int
    state: str = Field(description="e.g. WAR, ALLIED, DENOUNCED, NEUTRAL, SUZERAIN-style MAX_INFLUENCE.")


class WarDeclaration(BaseModel):
    turn: int
    attacker: int
    defender: int


class StatSeries(BaseModel):
    """One of the game's own replay datasets (the Hall of Fame graphs)."""

    dataset: str = Field(description="e.g. REPLAYDATASET_SCOREPERTURN.")
    label: str | None = None
    kind: Literal["per_turn", "event_count", "unknown"]
    rows: list[tuple[int, int, float]] = Field(
        default_factory=list,
        description="(player, turn, value). For event_count series, value is how many happened that turn.",
    )


class Moment(BaseModel):
    """A historic moment from the game's own timeline."""

    id: int
    type: str
    name: str | None = None
    turn: int
    player: int
    x: int | None = None
    y: int | None = None
    city_name: str | None = None
    era_raw: int | None = Field(None, description="Undecoded era field.")
    data: dict[str, int] = Field(
        default_factory=dict, description="Raw parameters, e.g. {'BUILDING': 50}: a row number or a player slot."
    )
    subjects: dict[str, str] = Field(
        default_factory=dict, description="Parameters decoded to types, e.g. {'BUILDING': 'BUILDING_PYRAMIDS'}."
    )


class SaveSnapshot(BaseModel):
    source_file: str | None = None
    game: GameInfo
    players: list[Player] = Field(default_factory=list)
    map: MapData | None = None
    cities: list[City] = Field(default_factory=list)
    diplomacy: list[DiploRelation] = Field(default_factory=list)
    wars: list[WarDeclaration] = Field(default_factory=list)
    stats: list[StatSeries] = Field(default_factory=list)
    moments: list[Moment] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list, description="Sections that could not be read cleanly.")
