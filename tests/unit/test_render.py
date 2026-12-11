"""Rendering: hex geometry, colors, map/save selection and the assembled page."""

from __future__ import annotations

import re
from pathlib import Path

from civ6chronicle.events.model import Event, EventLog
from civ6chronicle.model import City, GameInfo, MapData, Player, SaveSnapshot, StatSeries, Tile
from civ6chronicle.render import map_saves, render_book
from civ6chronicle.render.colors import assign_slots
from civ6chronicle.render.hexmap import neighbor, render_map
from civ6chronicle.story.chapters import Series
from civ6chronicle.story.model import Chapter, Fact, Story
from civ6chronicle.write.model import Book, Claim, Usage, WrittenChapter

PLAYERS = [
    Player(slot=0, kind="major", civilization_name="Spain", leader_name="Philip II"),
    Player(slot=1, kind="major", civilization_name="India"),
    Player(slot=2, kind="major", civilization_name="Hungary"),
    Player(slot=9, kind="city_state", civilization_name="Kandy"),
]


def test_hex_neighbors_match_civ6_offsets() -> None:
    """Odd rows sit half a hex east: the same neighbors Civ6EGRM computes."""
    assert neighbor(3, 2, "NE", 10, 6) == (3, 3) and neighbor(3, 2, "NW", 10, 6) == (2, 3)
    assert neighbor(3, 3, "NE", 10, 6) == (4, 4) and neighbor(3, 3, "SW", 10, 6) == (3, 2)
    assert neighbor(9, 1, "E", 10, 6) == (0, 1)  # wraps east-west
    assert neighbor(0, 5, "NE", 10, 6) is None  # no wrap at the poles


def test_protagonist_gets_first_color_and_city_states_are_neutral() -> None:
    slots = assign_slots(PLAYERS, protagonist=2)
    assert slots == {2: "1", 0: "2", 1: "3", 9: "city_state"}


def test_map_draws_territory_borders_and_labels() -> None:
    w, h = 8, 6
    owners = {(2, 2): 0, (3, 2): 0, (2, 3): 0, (3, 3): 0, (6, 4): 9, (6, 3): 9, (5, 4): 9}
    tiles = [
        Tile(index=y * w + x, x=x, y=y, terrain="TERRAIN_GRASS", owner=owners.get((x, y)))
        for y in range(h)
        for x in range(w)
    ]
    snap = SaveSnapshot(
        game=GameInfo(turn=10),
        players=PLAYERS,
        map=MapData(width=w, height=h, tiles=tiles),
        cities=[City(name="Madrid", name_tag="Madrid", owner=0, location=2 * w + 2, x=2, y=2, tile_owner=0)],
    )
    svg = render_map(snap, PLAYERS, assign_slots(PLAYERS, 0), "The world")
    assert 'class="own c-1"' in svg and 'class="border b-city_state"' in svg
    assert ">Madrid</text>" in svg and ">Spain</text>" in svg and ">Kandy</text>" in svg


def test_map_saves_pick_the_save_after_each_era() -> None:
    chapters = [
        Chapter(
            number=1,
            title="",
            era="Ancient Era",
            turn_start=1,
            turn_end=40,
            key_events=[],
            storylines=[],
            facts=[],
            event_count=0,
        ),
        Chapter(
            number=2,
            title="",
            era="Classical Era",
            turn_start=41,
            turn_end=60,
            key_events=[],
            storylines=[],
            facts=[],
            event_count=0,
        ),
    ]
    folder = Path("saves")
    names = [folder / f"AutoSave_{t:04d}.Civ6Save" for t in (10, 39, 41, 55)]
    picked = map_saves(folder, chapters, paths=names)
    assert picked == {1: names[2], 2: names[3]}


def test_eliminated_player_has_no_standing_after_record_stops() -> None:
    s = Series([(1, t, 2.0) for t in range(1, 8)])
    assert s.at(1, 7) == 2.0 and s.at(1, 8) == 2.0 and s.at(1, 20) is None


def small_book() -> tuple[Book, EventLog, Story]:
    events = [
        Event(
            id="E0001",
            key="a",
            turn=1,
            type="CITY_FOUNDED",
            actors=[0],
            city="Madrid",
            summary="Spain founded Madrid.",
            sources=["register:0"],
        ),
    ]
    stats = [
        StatSeries(
            dataset="REPLAYDATASET_SCOREPERTURN",
            kind="per_turn",
            rows=[(p, t, float(t * (p + 1))) for p in (0, 1) for t in range(1, 10)],
        )
    ]
    log = EventLog(
        game=GameInfo(turn=10),
        players=PLAYERS,
        saves=[],
        turns_with_saves=[],
        events=events,
        ongoing_wars=[],
        notes=[],
        stats=stats,
    )
    chapter = Chapter(
        number=1,
        title="The Ancient Era",
        era="Ancient Era",
        turn_start=1,
        turn_end=9,
        key_events=["E0001"],
        storylines=[],
        facts=["F0001"],
        event_count=1,
    )
    story = Story(
        game=log.game,
        players=PLAYERS,
        protagonist=0,
        importance={},
        reasons={},
        storylines=[],
        facts=[Fact(id="F0001", turn=9, text="Score: India 18, Spain 9.", values={}, sources=[])],
        chapters=[chapter],
    )
    written = WrittenChapter(
        number=1,
        era="Ancient Era",
        turn_start=1,
        turn_end=9,
        title="Founding <Days>",
        paragraphs=[[Claim(text="Spain founded Madrid.", cites=["E0001"]), Claim(text="India led.", cites=["F0001"])]],
        usage=Usage(model="test", input_tokens=0, output_tokens=0, cost_usd=0.0, cached=True),
    )
    return Book(title="The Chronicle of Spain", chapters=[written]), log, story


def test_page_links_every_citation_and_is_self_contained() -> None:
    book, log, story = small_book()
    html = render_book(book, log, story, maps={})

    assert "Founding &lt;Days&gt;" in html  # model text is escaped
    for cid in ("E0001", "F0001"):
        assert f'href="#src-{cid}"' in html and f'id="src-{cid}"' in html
    assert 'class="chart"' in html and "Table view" in html
    assert not re.search(r'(src|href)="https?://', html)  # no external resources


def test_refresh_follows_renumbered_events_and_drops_unsupported_claims() -> None:
    from civ6chronicle.write.sources import refresh

    def event(eid: str, key: str, turn: int, type_: str, actor: int, summary: str) -> Event:
        return Event(id=eid, key=key, turn=turn, type=type_, actors=[actor], summary=summary, sources=["x"])

    madrid = event("E0001", "CITY_FOUNDED:madrid", 3, "CITY_FOUNDED", 0, "Spain founded Madrid.")
    chapter = Chapter(
        number=1,
        title="",
        era="Ancient Era",
        turn_start=1,
        turn_end=9,
        key_events=[],
        storylines=[],
        facts=[],
        event_count=1,
    )
    written = WrittenChapter(
        number=1,
        era="Ancient Era",
        turn_start=1,
        turn_end=9,
        title="T",
        paragraphs=[
            [
                Claim(text="Spain founded Madrid.", cites=["E0001"]),
                Claim(text="India watched Spain found Madrid.", cites=["E0001"]),
            ]
        ],
        usage=Usage(model="test"),
    )
    book = Book(title="B", chapters=[written], sources={"E0001": madrid.key})

    # Re-detection found an earlier event, so Madrid is now E0002.
    newer = [
        event("E0001", "PLAYER_ELIMINATED:1", 2, "PLAYER_ELIMINATED", 1, "India was eliminated."),
        madrid.model_copy(update={"id": "E0002"}),
    ]
    log = EventLog(
        game=GameInfo(turn=10), players=PLAYERS, saves=[], turns_with_saves=[], events=newer, ongoing_wars=[], notes=[]
    )
    story = Story(
        game=log.game,
        players=PLAYERS,
        protagonist=0,
        importance={},
        reasons={},
        storylines=[],
        facts=[],
        chapters=[chapter],
    )
    fresh, warnings = refresh(book, log, story)
    assert [c.cites for c in fresh.chapters[0].paragraphs[0]] == [["E0002"]]
    assert len(warnings) == 1 and "India" in warnings[0]
    assert fresh.sources == {"E0002": madrid.key}
    assert book.chapters[0].paragraphs[0][0].cites == ["E0001"]  # the input book is untouched


def test_print_layout_drops_interactive_parts_and_shows_tables() -> None:
    book, log, story = small_book()
    html = render_book(book, log, story, maps={}, for_print=True)
    assert 'class="hit"' not in html and "<details" not in html and "<script>" not in html
    assert '<div class="table-view"><table>' in html and "@page" in html


def test_epub_is_well_formed_and_links_resolve(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ET
    import zipfile
    from datetime import UTC, datetime

    from civ6chronicle.render.epub import write_epub

    book, log, story = small_book()
    out = tmp_path / "book.epub"
    write_epub(book, log, story, maps={}, out=out, modified=datetime(2026, 1, 1, tzinfo=UTC))
    z = zipfile.ZipFile(out)
    first = z.infolist()[0]
    assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED
    assert z.read("mimetype") == b"application/epub+zip"
    pages = {n.rsplit("/", 1)[-1]: z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml")}
    for text in [*pages.values(), z.read("OEBPS/content.opf").decode()]:
        ET.fromstring(text)  # well-formed XML
    for page, text in pages.items():
        for target, frag in re.findall(r'href="([^"#]+\.xhtml)(?:#([^"]+))?"', text):
            assert target in pages, (page, target)
            assert not frag or f'id="{frag}"' in pages[target], (page, frag)
    assert 'href="sources.xhtml#src-E0001" epub:type="noteref"' in pages["ch1.xhtml"]
    assert "2026-01-01T00:00:00Z" in z.read("OEBPS/content.opf").decode()
    assert "var(" not in z.read("OEBPS/style.css").decode()


def test_find_browser_reports_a_missing_browser(tmp_path: Path) -> None:
    import pytest

    from civ6chronicle.render.pdf import PdfError, find_browser

    with pytest.raises(PdfError, match="browser not found"):
        find_browser(tmp_path / "no-such-browser.exe")
    fake = tmp_path / "chrome.exe"
    fake.write_bytes(b"")
    assert find_browser(fake) == fake


def test_refresh_restores_rejected_claims_the_data_now_supports() -> None:
    from civ6chronicle.write.model import RejectedClaim
    from civ6chronicle.write.sources import refresh

    def event(eid: str, key: str, summary: str) -> Event:
        return Event(id=eid, key=key, turn=3, type="MOMENT", actors=[0], summary=summary, sources=["x"])

    chapter = Chapter(
        number=1,
        title="",
        era="Ancient Era",
        turn_start=1,
        turn_end=9,
        key_events=[],
        storylines=[],
        facts=[],
        event_count=2,
    )
    first = "Spain was the first in the world to find a new continent."
    late = "Spain was the first in the world to sail."
    written = WrittenChapter(
        number=1,
        era="Ancient Era",
        turn_start=1,
        turn_end=9,
        title="T",
        paragraphs=[[Claim(text="Spain founded Madrid.", cites=["E0001"])]],
        rejected=[
            RejectedClaim(
                paragraph=0, text=first, cites=["E0002"], reasons=["world first"], kept_paragraph=0, position=0
            ),
            RejectedClaim(
                paragraph=0, text=late, cites=["E0003"], reasons=["world first"], kept_paragraph=0, position=1
            ),
        ],
        usage=Usage(model="test"),
    )
    book = Book(title="B", chapters=[written], sources={"E0001": "a", "E0002": "b", "E0003": "c"})
    events = [
        event("E0001", "a", "Spain founded Madrid."),
        # The continent moment's summary now says it was a world first; sailing's still doesn't.
        event("E0002", "b", "Spain: First Discovery of a New Continent. (the first in the world)"),
        event("E0003", "c", "Spain: First Ship."),
    ]
    log = EventLog(
        game=GameInfo(turn=10), players=PLAYERS, saves=[], turns_with_saves=[], events=events, ongoing_wars=[], notes=[]
    )
    story = Story(
        game=log.game, players=PLAYERS, protagonist=0, importance={}, reasons={}, storylines=[], facts=[],
        chapters=[chapter],
    )  # fmt: skip
    fresh, warnings = refresh(book, log, story)
    assert [c.text for c in fresh.chapters[0].paragraphs[0]] == [first, "Spain founded Madrid."]
    assert [r.text for r in fresh.chapters[0].rejected] == [late]
    assert any("restored" in w for w in warnings)
