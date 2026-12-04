"""Write the book as an EPUB 3 e-book, using only the standard library.

An EPUB is a zip file: a `mimetype` entry (first, uncompressed), a pointer to the
package document, and XHTML pages listed in that package. Each chapter is one
page with its era map as inline SVG; the charts and sources are pages at the
back. Citations are marked as note references, so readers that support it show
the source in a pop-up. Charts are static here, with their tables shown.
"""

from __future__ import annotations

import uuid
import zipfile
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from ..events.model import EventLog
from ..model import SaveSnapshot
from ..story.model import Story
from ..write.model import Book
from .page import BookView, static_css, swatch_css

CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""


def xhtml(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
        'lang="en" xml:lang="en">\n'
        f'<head><meta charset="utf-8"/><title>{escape(title)}</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f"<body>\n{body}\n</body></html>\n"
    )


def book_id(log: EventLog, book: Book) -> str:
    """Stable for the same game and title, so re-exporting replaces the book in a library."""
    seed = "|".join([book.title, *(f"{p.slot}:{p.civilization}:{p.leader}" for p in log.players)])
    return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'civ6chronicle:' + seed)}"


def epub_files(
    book: Book, log: EventLog, story: Story, maps: dict[int, SaveSnapshot], modified: datetime | None = None
) -> dict[str, str]:
    """Every file of the EPUB (except `mimetype`), by path inside the zip."""
    view = BookView(book, log, story, maps, cite_href=lambda cid: f"sources.xhtml#src-{cid}")
    pages: list[tuple[str, str, str]] = [  # (file, title, body)
        ("title.xhtml", book.title, f"{view.header()}"),
    ]
    for ch in book.chapters:
        pages.append((f"ch{ch.number}.xhtml", ch.title, view.chapter(ch, noteref=True)))
    pages.append(("numbers.xhtml", "The game in numbers", view.numbers_section(interactive=False)))
    pages.append(("sources.xhtml", "Sources", view.sources_section(endnotes=True)))

    def href(anchor: str) -> str:
        return f"{anchor}.xhtml"

    nav = xhtml(
        "Contents",
        f'<nav epub:type="toc" id="toc"><h1>Contents</h1>{view.contents(href)}</nav>\n'
        '<nav epub:type="landmarks" hidden="hidden"><ol>'
        '<li><a epub:type="bodymatter" href="ch1.xhtml">Start</a></li>'
        '<li><a epub:type="endnotes" href="sources.xhtml">Sources</a></li></ol></nav>',
    )

    when = (modified or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
                '<item id="css" href="style.css" media-type="text/css"/>']  # fmt: skip
    spine = []
    files: dict[str, str] = {}
    for i, (name, title, body) in enumerate(pages):
        files[f"OEBPS/{name}"] = xhtml(title, body)
        props = ' properties="svg"' if "<svg" in body else ""
        manifest.append(f'<item id="p{i}" href="{name}" media-type="application/xhtml+xml"{props}/>')
        spine.append(f'<itemref idref="p{i}"/>')
    spine.insert(1, '<itemref idref="nav"/>')

    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid" xml:lang="en">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'<dc:identifier id="uid">{book_id(log, book)}</dc:identifier>\n'
        f"<dc:title>{escape(book.title)}</dc:title>\n"
        "<dc:language>en</dc:language>\n"
        "<dc:creator>Civ VI Chronicle</dc:creator>\n"
        f"<dc:description>{escape(view.subtitle())}. A history written from the game's save files.</dc:description>\n"
        f'<meta property="dcterms:modified">{when}</meta>\n'
        "</metadata>\n"
        f"<manifest>\n{chr(10).join(manifest)}\n</manifest>\n"
        f"<spine>\n{chr(10).join(spine)}\n</spine>\n"
        "</package>\n"
    )
    files["META-INF/container.xml"] = CONTAINER
    files["OEBPS/content.opf"] = opf
    files["OEBPS/nav.xhtml"] = nav
    files["OEBPS/style.css"] = static_css() + swatch_css(view.slots, resolve=True) + "\n"
    return files


def write_epub(
    book: Book,
    log: EventLog,
    story: Story,
    maps: dict[int, SaveSnapshot],
    out: Path,
    modified: datetime | None = None,
) -> None:
    files = epub_files(book, log, story, maps, modified)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        # The mimetype entry must come first and be stored uncompressed.
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for name, text in files.items():
            z.writestr(name, text, compress_type=zipfile.ZIP_DEFLATED)
