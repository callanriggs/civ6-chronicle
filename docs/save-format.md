# The `.Civ6Save` format: working notes

Verified against game version **1.0.12.54 (951533)**, single-player autosaves, Gathering Storm
ruleset. All integers are little-endian. "Hash" means the game's 32-bit hash of a type name;
the game's own `Types` table (`DebugGameplay.sqlite`) maps every hash back to its name.

## 1. Container

| Part | Contents |
|---|---|
| `CIV6` magic, `u32` version, `u32` | |
| Header | Typed key/value entries (see §2): settings plus one block per player slot |
| Small zlib streams | Not used |
| Last `MOD_TITLE` string | Marks the end of the header |
| Main block | zlib, split into chunks, each preceded by its `u32` length. 64 KiB except the last chunk. Ends in a `00 00 FF FF` sync flush with no final block (use a streaming decompressor) |
| Trailer (~19 KB) | Not decoded |

The main block decompresses to roughly 10 MB early in a game and 27 MB by turn 500.

## 2. Header entries

`[u32 key][u32 type][payload]`

| Type | Payload |
|---|---|
| 1, 2, 3, 0x0A | 12 bytes; for type 2 (int) the value is the last 4 bytes |
| 4, 5 | String: `u16 length`, 6 bytes of flags, then `length` bytes including a NUL |
| 6 | UTF-16 string: `u16 char count`, 6 bytes, then `2 × count` bytes |
| 0x14, 0x0D | 16 bytes |
| 0x18 | Embedded zlib blob: `u16 length`, 6 bytes, `u32 1`, `u32 raw size`, `u32 compressed size`, data |
| 0x0B | Some kind of array; layout unknown (the parser does not walk the header in order) |

Keys used:

| Key | Type | Meaning |
|---|---|---|
| `05D9B099` | str | Game speed (`GAMESPEED_EPIC`) |
| `0B835C40` | str | Map size (`MAPSIZE_STANDARD`) |
| `7FB416A8` | str | Difficulty |
| `3A0545DA` | str | Game version |
| `1E4C13B0` | utf16 | Save name |
| `584C6027` | str | Map script, as JSON of every translation |
| `6BB7B2A1` | str | Leader of the human player who saved |
| `1A96522F` | int | Player slot number, which starts each player block |
| `6288EB31` | str | `LOC_CIVILIZATION_*_ADJECTIVE` |
| `9D5E5C2F` | str | Civilization type |
| `E8CD5E5F` | str | Leader type |

The header lists **every slot offered at setup**, including city states that were never
placed. The slots actually in the game are the ones with a value in the turn table (§3.1).

## 3. Main block

### 3.1 Turn table (offset ~0x75)

Key `F3E6941E`, then `u32 1`, `u32 2`, then 64 × `i32`, one per slot (-1 = unused).
Current turn = max + 1. Individual slot values can lag (in one game the human's stayed at 66
while the game reached turn 523), so they say nothing about elimination.

Slots: 0–N majors, then city states; **62 = Free Cities, 63 = Barbarians.**

### 3.2 Map tiles

A marker (`0E 00 00 00 0F 00 00 00 06 00 00 00`, plus two fallbacks), `i32` tile count, then
tiles in row-major order (`x = i % width`). Each tile is a 55-byte record plus extras:

| Offset | Field |
|---|---|
| +12 | Terrain hash |
| +16 | Feature hash (`FFFFFFFF` = none) |
| +27 | Resource hash |
| +33 | Improvement hash (goody huts and barbarian camps are improvements) |
| +40 | `i16` appeal |
| +45/46/47 | River flags, river and cliff bitmaps |
| +49 | Ownership flags: ≥ 64 means a 17-byte owner block follows |
| +51 | Overlay count: 1/2/3 → 24/44/64 extra bytes |

Owner slot = the 5th byte from the end of the tile (255 = flooded, unowned). Ski resorts,
mountain tunnels, Galápagos, Pamukkale and barricades add 20 bytes that no flag announces.
The parser checks each length guess by testing that the next tile starts with a valid terrain
and feature hash.

### 3.3 City register

`04 00 00 00 "City" [u32 len][name] [u16 owner][u16 ?][u16 civ city index][u16 ?][u16 tile index]…`
The name is `LOC_CITY_NAME_*`, or the text the player typed. The register keeps records for
cities that were captured or razed, so the owner here can differ from the city tile's owner.

### 3.4 Diplomacy

`[u32 5][u32 player][u32 other][u32 len]"DIPLO_STATE_*"`. The real table is one run per
player with `other` counting up. Records with the same layout elsewhere (e.g. inside
friendship deals) can contradict it and must be ignored.

### 3.5 War declarations

`AC1EDFEB AC1EDFEB [u32 turn][u32 attacker][u32 ?][u32 defender]`. The same war appears
several times; deduplicate on all three values.

### 3.6 Statistics history: `GAME_SUMMARY` (new)

`[u32 12]"GAME_SUMMARY"[u32 3][u32 count]`, then for each of the 24 datasets:

```
[u32 len]"REPLAYDATASET_*"  [u32 len]"LOC_HOF_GRAPH_*" (label)
[u32 0][u8 ?][u32 kind]     kind 1 = value every turn, 2 = event counter
[u32 rows] rows of [i32 player][i32 turn][i32 value × 256]
```

This covers the **whole game from turn 1 in every save**. Per-turn series: score, science,
culture, faith, gold, era score. Event counters, where each row means "player did it N times
on this turn": cities built, captured, lost and destroyed; wonders; buildings; districts;
great people; pantheons; religions; wars declared, received and won; combats; units killed;
governors.

### 3.7 Historic moments (new)

Each record contains a fixed block:

`[u32 moment hash][i32 turn][i32 x][i32 y][i32 player][i32 id][u32 era?]`

x/y are -9999 when the moment has no map location. IDs are stable across saves of the same
game. The turn-523 test save held 1,863 moments.

The parameters follow: one unknown byte, a u32 count, then that many pairs:

`[u32 MOMENT_DATA_* key hash][i32 value]`

Keys include `MOMENT_DATA_BUILDING`, `_GREAT_PERSON_INDIVIDUAL`, `_RELIGION`, `_BELIEF`,
`_FEATURE`, `_DISTRICT`, `_UNIT`, `_TECHNOLOGY`, `_CIVIC`, `_GOVERNMENT` and `_CONTINENT`. Their
values are **row numbers**, not hashes: the row's position (by `rowid`) in that table of the
rules database the game was played with (`Buildings`, `GreatPersonIndividuals`, `Religions`...).
`_TARGET_PLAYER` and `_CITY_STATE_PLAYER` hold player slots. After the pairs, a
`LOC_CITY_NAME_*` string often names the moment's city. A few moment types (e.g. "city built
near a floodable river") don't follow this layout; their parameters are skipped.

How this was checked, on a 100-turn game: each wonder moment says whether the wonder belongs
to the current era or an earlier one, and each great-person moment says the same of the
person. Read as row numbers, all 22 agreed with the eras in the database; shifted by one row
either way, only 12 and 15 did. The other values fit too: India's unique unit decoded to the
Varu and Russia's unique district to the Lavra, natural-wonder moments to natural wonders,
pantheon moments to pantheon beliefs and religion founders to Great Prophets.

Row numbers depend on the game's DLC and rules, and the game's database cache only holds the
rules of the game loaded last. So the parser checks every save: wonder moments must decode
to wonders, religion founders to Great Prophets and natural-wonder moments to natural
wonders. If any doesn't, no parameter in that save is decoded, and a warning says to load the
game and rebuild the lookups.

## 4. Open questions

- **City-states' cities** are not in the city register. One appears there only once a
  civilization takes it, so a capture of a city-state's city is recognised from the capture
  and loss counters plus the city's name.
- **Custom religion names** (`RELIGION_CUSTOM_*`) are typed by the player and stored
  elsewhere.
- **The era field** in moment records (not a type hash).
- **The 0x0B header type**, the trailer, and the unnamed tile fields.
- **Which game a save belongs to.** The GUID at the start of the main block was identical
  across two different games, so it is not a game ID.
