# Civ VI Chronicle

Turn a game of *Sid Meier's Civilization VI* into an illustrated history book. Claude writes one chapter per era. Each chapter comes with border maps and charts, and every claim in it is tied to real events extracted from the game's save files.

> **Status:** Phase 6 complete: the pipeline runs end to end, from save files to an illustrated book with era maps and charts, as a web page, a PDF and an EPUB. Tested on real saves from three games.

---

## 1. What it does

1. **Collect.** You play a normal game while a file watcher copies the autosave from every turn.
2. **Parse.** Each save is read into structured data: players, cities, tile ownership, diplomacy and stats.
3. **Detect events.** Consecutive turns are compared to produce an event log: a city founded, captured or razed; a war declared or peace made; a wonder built; a great person recruited; a religion founded; land gained or lost. Each event has an ID, a turn, the players involved and details.
4. **Score and group.** Events are ranked by importance and grouped into storylines, for example "The war with India".
5. **Write.** Claude writes one chapter per era and carries a running summary forward so the story stays consistent. Every claim must cite event IDs. A validation step rejects any claim without a valid citation.
6. **Render.** The output is a single web page (PDF/EPUB later) with the chapters, a border map at the end of each era, and charts.

The key idea: **the LLM writes the prose, but the facts come from the save files.** The citation check keeps the story honest.

---

## 2. Data sources

| Source | What we use it for | Licence / status |
|---|---|---|
| **Your autosaves** (`Documents\My Games\Sid Meier's Civilization VI\Saves\Single\auto`) | The raw game state, one file per turn | Your data. Never committed |
| **Civ6EGRM** (SamuelH91) | Reference code for decoding saves: civs, map tiles, borders, cities, diplomacy, wars. Its file watcher collects saves | MIT. Logic is ported with credit, not imported |
| **civ6save-editing** (lucienmaloney) | Original notes on the save format and how it's compressed | Reference only |
| **Civ VI game data** (the cached rules database `DebugGameplay.sqlite`, plus the English text XML in the install) | Turning the game's number codes back into names ("Pyramids", "Hypatia") | From your own install. We commit only a small derived lookup file |
| **CivVIReplay v6.0** (keride) | Optional cross-check: its command-line tool exports per-turn stats as JSON, which we can compare against our parser | Closed source, no licence. Run only, never copied. Contains upload addresses, so it is run offline only. Not run yet |

---

## 3. How a save file works (plain English)

- A `.Civ6Save` is a small readable header followed by **one large compressed block** (about 1 MB compressed, 12 MB uncompressed).
- The compression is standard zlib, cut into 64 KB pieces with a 4-byte length before each piece. Unpacking it takes a few lines of code.
- The unpacked data has **no labels or table of contents**. Parsers find things by searching for known byte patterns and reading the bytes that follow.
- Game items (terrain, buildings, wonders, great people, religions) are stored as **32-bit number codes (hashes)**, not names. The game's own `Types` table maps every code back to a name, which solves the lookup problem.

---

## 4. What we can read

| Data | Confidence | Notes |
|---|---|---|
| Current turn, game settings | ✅ Done | Turn table in the main block; settings from the header |
| Civs and leaders | ✅ Done | Per-slot header blocks |
| Map tiles and who owns each one (borders) | ✅ Done | Every tile read cleanly in all 20 test saves |
| Cities: name, owner, location | ✅ Done | The register keeps old records in time order, so it records every change of owner and every city lost and refounded |
| Diplomatic state between every pair of players | ✅ High | War, alliance, denounced, city-state suzerain… |
| War declarations: who, on whom, which turn | ✅ High | |
| Stat history (score, science, culture, faith, gold, era score) | ✅ Done | The game's own `GAME_SUMMARY`: every player, every turn **from turn 1**, in every save |
| Event counters (cities founded/captured/lost/destroyed, wonders, great people, religions, pantheons, wars) | ✅ Done | Same section: who did it and on which turn |
| Historic moments (the game's own timeline) | ✅ Done | Type, turn, player, map location, city. 1,863 moments by turn 523 |
| Which wonder / great person / religion exactly | 🔴 Research | Counters and moments say who and when, not which. Wonder moments give the tile |
| Current era | 🔴 Research | Moments include era starts (with golden/dark age) per player; the global era field is not decoded |

---

## 5. Events detected (Phase 2 ✅)

| Event | How | Turn known for |
|---|---|---|
| City founded, captured, razed, transferred (deal/loyalty) | City register + counters + moments; save comparison narrows the rest | The whole game. A few transfers get a turn range |
| War declared | War records | The whole game |
| Peace, alliance, friendship, denouncement, suzerain change | Compare diplomacy between saves | Only turns with saves |
| Land won or lost, a civ eliminated | Compare tile owners between saves | Only turns with saves |
| Wonder built, great person earned, pantheon, religion | Counters merged with moments (who, when, where). Which one: research | The whole game |
| Era changes, golden/dark/heroic ages | "Era started" moments per player | The whole game |
| Every other historic moment | Moment records | The whole game |

Turn 523 test game: 2,054 events, 7 with a turn range instead of an exact turn.

### Story plan (Phase 3 ✅)

- Every event gets an **importance score** (0–100) with the reasons recorded. The game's own era-score rating of each historic moment is used.
- **Storylines** group events into threads: wars (declaration → captures → peace), faith, wonders, city-states, world firsts, and one arc per civilization.
- **Chapters**: one per era, each with its key events, active storylines and **facts** (standings, score-lead changes, cities held, tallies).
- Chapters will cite events (`E…`) and facts (`F…`).
- Turn 523 test game: 7 chapters, 38 storylines and 72 facts.

---

## 6. Tech stack

- **Python 3.12+**, with a standard `venv` + pip
- **pydantic v2**: typed models for turn snapshots and events, with JSON output
- **pytest**: tests for the parser and event detection
- **Typer**: command-line interface (`chronicle parse | detect | write | render`)
- **Anthropic Python SDK**: chapter writing with structured output, so every claim carries event IDs
- **SVG generated in Python**: hex border maps, with no Qt or numpy dependency
- **Altair (Vega-Lite)**: charts
- **Jinja2**: the single HTML page. WeasyPrint or Pandoc later for PDF/EPUB

---

## 7. Repo layout

```
civ6-chronicle/
├─ pyproject.toml  README.md  LICENSE  .gitignore  .env.example
├─ docs/save-format.md          # running notes on the file format
├─ data/lookups/                # hash → name tables generated from the game databases
├─ src/civ6chronicle/
│   ├─ save/                    # Phase 1: unpack + read players, tiles, cities, diplomacy, stats
│   ├─ model.py                 # data models
│   ├─ events/                  # Phase 2: event detection
│   ├─ story/                   # Phase 3: importance scoring, storylines
│   ├─ write/                   # Phase 4: prompts, Claude client, citation validator
│   ├─ render/                  # Phase 5: maps, charts, HTML templates
│   └─ cli.py
├─ scripts/                     # one-off reverse-engineering probes
└─ tests/
    ├─ unit/                    # small synthetic test data, committed
    └─ integration/             # real saves, skipped unless CIV6_SAVES_DIR is set
```

Save files and API keys are never committed: they're covered by `.gitignore`, and the API key goes in `.env` (with a committed `.env.example`).

---

## 8. Phases

| Phase | Deliverable | Status |
|---|---|---|
| 0 | Save format explained, stack and layout agreed | ✅ Done |
| 1 | Parser: one save → JSON. Name lookups. Tested on real saves | ✅ Done |
| 2 | Event detection: consecutive turns → event log with IDs | ✅ Done |
| 3 | Importance scoring and storyline grouping | ✅ Done |
| 4 | Chapter writing with Claude, running summary and citation validation | ✅ Done |
| 5 | Rendering: HTML page with chapters, era maps and charts | ✅ Done |
| 6 | PDF and EPUB export | ✅ Done |

Each phase ends with a summary and a go-ahead before the next one starts.

---

## 9. Open questions and risks

- **Collecting a full game:** Civ VI keeps only about 10 autosaves, so the file watcher must run for the whole game.
- **Format fragility:** game patches, DLC and mods can move data around. The parser should fail loudly and say what it couldn't read.
- **Research items:** wonder placement, great-person owner, current era, and the stat-history values may take several attempts to decode.
- **CivVIReplay:** it's only used as a cross-check, and only run with its internet access blocked.

---

## 10. Credits

- **Civ6EGRM** by SamuelH91 (MIT): save parsing logic and the file watcher
- **civ6save-editing** by lucienmaloney: save format research
- **CivVIReplay** by keride: reference
- **Firaxis Games**: *Civilization VI* and its game data, the source of every name
