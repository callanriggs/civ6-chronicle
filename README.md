# Civ VI Chronicle

**"What actually happened in that game?"** Civ VI Chronicle turns a finished game of *Sid Meier's Civilization VI* into an illustrated history book.

It reads the game's autosaves, works out what happened and when (cities founded and captured, wars, wonders, religions, eras, eliminations), and has Claude write one chapter per era. Every sentence cites the events it's based on, and plain code checks each citation before it reaches the page. The book comes with a border map at the end of every era and charts of the whole game, as a web page, a PDF or an EPUB.

<table>
  <tr>
    <td align="center" valign="top" width="33%">
      <img src="docs/screenshots/chapter.png" width="260" alt="Chapter 3, The Golden Age of Philip II: paragraphs about the Medieval Era with numbered citations after each sentence"><br>
      <sub><b>Chapters.</b> One per era, written by Claude. Every sentence cites the events behind it.</sub>
    </td>
    <td align="center" valign="top" width="33%">
      <img src="docs/screenshots/era-map.png" width="260" alt="Hex map of the known world at turn 99, with each civilization's territory in its own colour and every city labelled"><br>
      <sub><b>Era maps.</b> Borders and cities at the end of each era, read from the save.</sub>
    </td>
    <td align="center" valign="top" width="33%">
      <img src="docs/screenshots/charts.png" width="260" alt="Line chart of each civilization's score over 99 turns, with the Ancient, Classical and Medieval eras shaded"><br>
      <sub><b>Charts.</b> The game's own per-turn stats, with eras as bands.</sub>
    </td>
  </tr>
</table>

---

## What it makes

| Part | What you see | Where it comes from |
|---|---|---|
| **Chapters** | One per era, titled by Claude, written as short claims. Each ends in numbered citations that link to the sources at the back. | Claude Opus 5.5, given only that era's events and facts |
| **Era maps** | Hex terrain, every civilization's territory, borders and cities, cropped to the known world. Every territory and city is labeled. | The save made just after the era's last turn |
| **Charts** | Score, science, culture and faith per turn for every civilization, with eras as bands, a hover readout and a table view. Eliminated civilizations say so. | The game's own per-turn history |
| **Sources** | Every cited event or fact, and exactly where in the saves it was read. | The event log and story plan |

Each civilization keeps one colour on every map and chart, and yours is always blue. The colours are checked for colour blindness, and labels mean nothing depends on colour alone. The page has light and dark modes.

Three formats come from the same parts:
- **Web page:** one self-contained file, no network.
- **PDF:** A4, with a title page, each chapter on a new page, page numbers and clickable citations. It's printed by the Chrome, Edge or Chromium you already have.
- **EPUB:** built with the standard library. Citations are note references, so Apple Books, Kobo and Thorium show the source in a pop-up.

## The interesting problems

- **An undocumented binary format.** A `.Civ6Save` is a header, then a zlib-compressed body of tagged sections. The parser reads players, every map tile and its owner, the city register, diplomacy, war declarations, the historic-moments timeline and the game's per-turn stats. Anything unreadable becomes a warning, not a crash. [docs/save-format.md](docs/save-format.md) records what's known, including what isn't.
- **Numbers that point into the rules.** Each historic moment says what it's about (*which* wonder, great person, religion or pantheon belief), but as a row number in the game's rules database, not a name. Which row is which depends on the DLC and game mode in use. The decoding was checked against the game's own era rules: all 22 wonder and great-person moments in a 100-turn game agree. Every save is checked again on parsing. If a wonder decodes to something that isn't a wonder, or a religion's founder to someone who isn't a Great Prophet, the parser leaves all the names out instead of printing wrong ones.
- **History from snapshots.** A save holds the present, not a log. Most history comes from the latest save alone: the game keeps per-turn counters (cities founded, captured, razed, wonders, great people), a city register that keeps old records when cities change hands, war declarations and the moments timeline. Counters and moments describing the same thing are merged into one event with both sources. Peace, alliances, denunciations, suzerains, territory and eliminations only exist as current state, so they come from comparing consecutive saves.
- **Exact turns when you can't see them.** A counter says *that* a city was founded in a turn window, the register says *which* city, and comparing saves says *when* its record first appeared. Intersecting the three narrows most events to one turn. When it can't, the event keeps an honest turn range.
- **Not everyone with no land is dead.** The Māori start at sea with no cities, so "owns nothing" isn't elimination. The game stops recording a player's score when they're eliminated, so that's the signal: the Māori in the test game were eliminated on turn 8 without founding a city.
- **Grounding the writing.** Claude answers in structured JSON: paragraphs of claims, each listing the event (`E0042`) and fact (`F0007`) IDs it relies on. Facts cover what no single event says: standings at an era's end, changes of score leader, cities held, tallies of battles. A validator then removes any claim that:
  - cites nothing, or an ID that wasn't in its chapter's material;
  - names a civilization, leader or city that none of its citations involve;
  - mentions a turn none of its citations happened on;
  - claims a world first that wasn't one. The game separates "first in the world" from "first for this civilization", and the model kept blurring them.
- **Citations that survive better detection.** Event IDs are numbered in turn order, so finding one new event shifts every later ID. A book records the stable key behind every ID it cites. When the event log is rebuilt, rendering maps each citation to its new ID and validates every claim again. Anything the data no longer supports is left out, with a warning. That's how two sentences about the eliminated Māori "lagging far behind" were caught after the fact. It works the other way too: two true sentences about world firsts, rejected because the game's own wording didn't say "world", came back for free once that wording was fixed.
- **Choosing what matters.** Every event gets an importance score from 0 to 100, with its reasons recorded. Capitals, world firsts, major civilizations and your own civilization count for more, and historic moments use the game's own era-score rating. Wars are rebuilt into conflicts from declarations, captures and peace. Each chapter gets its key events, active storylines and facts.
- **Paying for it carefully.** By default, writing only estimates the cost, using the free token-counting endpoint. Responses are cached by request, so re-running is free. A cost cap stops the run before any request that could exceed it. A 100-turn game, three chapters long, cost US$0.17.
- **Hex maps that aren't mirrored.** Civ VI uses offset rows of pointy-top hexes, with odd rows shifted east, row 0 in the south, and wrapping east to west. The neighbour maths matches Civ6EGRM's, and tiles of each kind are merged into one SVG path, which keeps a 4,500-tile map small.

## Architecture

```
┌──────────────────┐  parse   ┌──────────────┐  detect  ┌──────────────┐  story   ┌──────────────────┐
│ .Civ6Save files  │ ───────▶ │  snapshots   │ ───────▶ │  event log   │ ───────▶ │ chapters, facts, │
│ (one per turn)   │          │  (typed JSON)│          │ E0001, E0002 │          │ storylines, score│
└──────────────────┘          └──────────────┘          └──────────────┘          └────────┬─────────┘
                                                                                           │ write
┌──────────────────┐  render  ┌──────────────────────────────────────────┐                 ▼
│ HTML · PDF · EPUB│ ◀─────── │ book.json: validated claims + citations  │ ◀─── Claude + validator
│ maps and charts  │          └──────────────────────────────────────────┘     (cached, capped)
└──────────────────┘
```

- **One command per step.** Each step writes a JSON file the next one reads, so any step can be re-run or inspected on its own. Only `write` calls an API.
- **Everything else is deterministic.** The same saves always give the same event IDs, story plan, validation and pages.
- **Typed throughout.** Every stage's output is a pydantic model, from a single tile to a written chapter.

### Repository layout

```
src/civ6chronicle/
  save/          the save format: container, players, tiles, cities, diplomacy, stats, moments
  parse.py       parse_save(): runs each section, collects warnings
  model.py       typed snapshot of one save
  events/        history.py (from the latest save), diff.py (between saves), detect.py (merge, number, describe)
  story/         score.py (importance), storylines.py (wars, threads, arcs), chapters.py (eras, key events, facts)
  write/         prompt.py, writer.py (API, cache, cost cap), validate.py (citation checks),
                 sources.py (citations across rebuilt logs)
  render/        page.py (shared book parts), hexmap.py (SVG maps), charts.py (SVG charts),
                 colors.py, pdf.py (headless browser print), epub.py (EPUB 3)
  lookups.py     game hash -> type -> English name
  cli.py         the `chronicle` command
scripts/         build_lookups.py: name tables from a local game install
tests/           unit/ (synthetic data) and integration/ (real saves, opt-in)
docs/            save-format.md
```

## Data sources

| Data | Source |
|---|---|
| Game history | Your own autosaves (`.Civ6Save`), one per turn |
| Names of civilizations, leaders, wonders, moments | The game's cached rules database and English text, from a local install |
| Chapter text | Claude Opus 5.5 via the Anthropic API (needs your own key) |

Saves, anything parsed from them, and the API key are never committed.

## Running it locally

**Requirements:** Python 3.12+, an Anthropic API key (only for writing), and Chrome, Edge or Chromium (only for the PDF).

### 1. Install

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows (macOS/Linux: source .venv/bin/activate)
pip install -e ".[dev]"
cp .env.example .env              # then fill in ANTHROPIC_API_KEY
```

### 2. Collect saves while you play

In the game's options, set **Turns between autosaves** to 1 and **Number of autosaves to keep** as high as it goes. To be safe, also run a file watcher while you play that copies each new autosave somewhere else. Civ6EGRM's `runFileWatcher.py` works. Autosaves are in `Documents/My Games/Sid Meier's Civilization VI/Saves/Single/auto`.

### 3. Build the book

```bash
chronicle detect path/to/saves -o events.json --show                    # numbered event log
chronicle story events.json -o story.json --show                        # chapters, storylines, facts
chronicle write --events events.json --story story.json -o book.json    # estimate the cost (free)
chronicle write --events events.json --story story.json -o book.json --yes   # write the chapters
chronicle render --book book.json --events events.json --story story.json --saves path/to/saves \
    -o book.html -o book.pdf -o book.epub
```

`chronicle parse save.Civ6Save --indent 2` dumps a single save as JSON. Add `--no-tiles` to skip the ~4,500 map tiles.

Optional settings for `write`:

| Option | Use |
|---|---|
| `--model`, `--effort` | Another Claude model, or effort level (default: Claude Opus 5.5, medium) |
| `--max-cost` | Stop before any request that could take the run past this many US dollars (default 1.00) |

For `render`, `--browser` (or `CHRONICLE_BROWSER`) picks the browser that prints the PDF.

### Regenerating name lookups

`src/civ6chronicle/data/lookups.json` maps the game's type hashes to names, and holds the rules tables that moment parameters point into. Rerun this after a game patch or new DLC. Because the game's database cache only holds the rules of the game loaded last, load the game you want a book of first (opening any of its saves is enough). New tables are merged with the existing file, so no names are lost.

```bash
python scripts/build_lookups.py   # defaults to the standard Steam and cache locations
```

## Tests

```bash
pytest                                            # unit tests on synthetic data
CIV6_SAVES_DIR="path/to/saves" pytest             # plus every real save in that folder
```

The unit tests cover the parser, event detection, story planning, validation (with a fake API client, so they cost nothing) and rendering, including a well-formed EPUB with no broken links. The integration tests parse every real save and check:
- Every section parses and passes sanity checks.
- Later saves of a game extend its history without rewriting it.
- The event log has unique, chronological IDs and a source for every event.
- Every counted capture, wonder and religion is accounted for.
- Cities held, replayed from events, match the map.

## Roadmap

- Read player-named (custom) religions. The game stores their names apart from the rules.

## Credits

- **[Civ6EGRM](https://github.com/SamuelH91/Civ6EGRM)** by SamuelH91 (MIT): decompression, tile, city, diplomacy and war parsing were ported from it. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **[civ6save-editing](https://github.com/lucienmaloney/civ6save-editing)** by lucienmaloney: early documentation of the save container and compression.
- **[Civ VI Replay](https://sourceforge.net/projects/civ-vi-replay/)** by keride: a reference. No code used.

## Disclaimer

Civ VI Chronicle is a personal portfolio project, not affiliated with Firaxis Games or 2K. The chapters are written by an AI. Every claim is checked against its cited sources, but the prose can still put things more strongly than the data does. The sources at the back show what each sentence rests on.

## License

The code is released under the [MIT License](LICENSE). *Civilization VI*, its game data and your save files are not part of this repo and keep their own terms.
