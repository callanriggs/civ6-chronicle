"""Assemble the book: shared pieces for the web page, the printed PDF and the EPUB.

Every fragment is well-formed XML as well as HTML, so the EPUB can use the same
chapters, maps and charts as the page. Colors are design tokens (CSS variables)
in the page; `static_css` resolves them to plain light-mode values for e-readers,
many of which do not support CSS variables.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from html import escape

from ..events.model import EventLog
from ..lookups import humanize
from ..model import SaveSnapshot
from ..story.model import Story
from ..write.model import Book, WrittenChapter
from .charts import line_chart
from .colors import DARK, LIGHT, NEUTRAL, assign_slots
from .hexmap import render_map

CHARTS = [
    ("REPLAYDATASET_SCOREPERTURN", "Score"),
    ("REPLAYDATASET_SCIENCEPERTURN", "Science per turn"),
    ("REPLAYDATASET_CULTURE", "Culture per turn"),
    ("REPLAYDATASET_FAITHPERTURN", "Faith per turn"),
]

TOKENS_LIGHT = {
    "page": "#f9f9f9", "surface": "#ffffff", "ink": "#191919", "ink-2": "#666666", "grid": "#e7e7e7",
    "axis": "#c2c2c2", "ring": "rgba(11,11,11,0.10)", "band": "rgba(0,0,0,0.035)",
    "ocean": "#dbe6ef", "coast": "#e6eef4", "land": "#ece7dd", "mountain": "#d6cfc2",
}  # fmt: skip
TOKENS_DARK = {
    "page": "#0b0b0b", "surface": "#191919", "ink": "#efefef", "ink-2": "#9c9c9c", "grid": "#303030",
    "axis": "#474747", "ring": "rgba(255,255,255,0.10)", "band": "rgba(255,255,255,0.04)",
    "ocean": "#18222c", "coast": "#1f2a35", "land": "#2b2925", "mountain": "#3b3731",
}  # fmt: skip


def tokens(dark: bool) -> dict[str, str]:
    out = dict(TOKENS_DARK if dark else TOKENS_LIGHT)
    out.update({f"civ-{i + 1}": c for i, c in enumerate(DARK if dark else LIGHT)})
    out.update({f"civ-{role}": pair[1 if dark else 0] for role, pair in NEUTRAL.items()})
    return out


def _decls(dark: bool) -> str:
    return f"color-scheme: {'dark' if dark else 'light'}; " + " ".join(f"--{k}: {v};" for k, v in tokens(dark).items())


def token_css() -> str:
    """Light by default; dark when the system asks, unless the reader chose; always light on paper."""
    return (
        f":root {{ {_decls(False)} }}\n"
        f'@media (prefers-color-scheme: dark) {{ :root:where(:not([data-theme="light"])) {{ {_decls(True)} }} }}\n'
        f':root[data-theme="dark"] {{ {_decls(True)} }}\n'
        f"@media print {{ :root, :root[data-theme] {{ {_decls(False)} }} }}\n"
    )


SANS = 'system-ui, -apple-system, "Segoe UI", sans-serif'

BASE_CSS = f"""
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--page); color: var(--ink);
  font: 18px/1.65 Georgia, "Iowan Old Style", "Palatino Linotype", serif; }}
.sans, figure, nav, .meta, .sources, .era-note, button, h2 small {{ font-family: {SANS}; }}
main {{ max-width: 46rem; margin: 0 auto; padding: 3rem 1.25rem 5rem; }}
header h1 {{ font-size: 2.4rem; line-height: 1.15; margin: 0 0 .4rem; }}
.meta {{ color: var(--ink-2); font-size: .9rem; }}
nav ol {{ padding-left: 1.2rem; font-size: .95rem; }}
nav a, .cite a {{ color: inherit; }}
h2 {{ font-size: 1.7rem; margin: 3.5rem 0 .2rem; line-height: 1.2; }}
h2 small {{ display: block; font-size: .85rem; font-weight: normal; color: var(--ink-2); margin-bottom: .2rem; }}
.era-note {{ color: var(--ink-2); font-size: .9rem; margin: 0 0 1.5rem; }}
p {{ margin: 0 0 1.1rem; }}
.cite {{ font-family: {SANS}; font-size: .62em; color: var(--ink-2); vertical-align: super; line-height: 0;
  margin-left: 1px; }}
.cite a {{ text-decoration: none; }}
.cite a:hover, .cite a:focus {{ text-decoration: underline; }}
figure {{ margin: 2rem 0; background: var(--surface); border-radius: 12px; padding: 1rem;
  box-shadow: 0 0 0 1px var(--ring); }}
figcaption {{ font-size: .85rem; color: var(--ink-2); margin-top: .5rem; }}
.chart-title {{ font-size: 1rem; color: var(--ink); font-weight: 600; margin: 0 0 .4rem; }}
svg {{ display: block; width: 100%; height: auto; }}
.t-ocean {{ fill: var(--ocean); }} .t-coast {{ fill: var(--coast); }}
.t-land {{ fill: var(--land); }} .t-mountain {{ fill: var(--mountain); }}
.own {{ fill-opacity: .55; }}
.border {{ fill: none; stroke-width: 1.3; stroke-linecap: round; }}
.city {{ fill: var(--ink); stroke: var(--surface); stroke-width: 1; }}
.city-label, .terr-label {{ font-family: {SANS}; font-size: 6px; fill: var(--ink); paint-order: stroke;
  stroke: var(--surface); stroke-width: 1.6px; stroke-linejoin: round; text-anchor: middle; }}
.terr-label {{ font-size: 8.5px; font-weight: 700; letter-spacing: .04em; text-transform: uppercase; }}
.terr-cs {{ font-size: 6px; font-weight: 600; fill: var(--ink-2); }}
.legend {{ list-style: none; display: flex; flex-wrap: wrap; gap: .3rem 1rem; padding: 0; margin: 0 0 .5rem;
  font-size: .8rem; color: var(--ink-2); }}
.legend li {{ display: inline-block; margin-right: .8rem; }}
.swatch {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: .35rem;
  vertical-align: -1px; }}
.grid {{ stroke: var(--grid); stroke-width: 1; }} .axis {{ stroke: var(--axis); stroke-width: 1; }}
.tick, .era-label {{ font-family: {SANS}; font-size: 10px; fill: var(--ink-2); font-variant-numeric: tabular-nums; }}
.era-band {{ fill: var(--band); }}
.line {{ fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }}
.end-dot {{ stroke: var(--surface); stroke-width: 2; }}
.direct-label {{ font-family: {SANS}; font-size: 10.5px; fill: var(--ink); }}
.crosshair {{ stroke: var(--axis); stroke-width: 1; }}
.hit {{ fill: transparent; cursor: crosshair; }}
.chart {{ position: relative; }}
.tooltip {{ position: absolute; pointer-events: none; background: var(--surface); color: var(--ink);
  box-shadow: 0 0 0 1px var(--ring), 0 4px 14px rgba(0,0,0,.12); border-radius: 8px; padding: .45rem .6rem;
  font-size: .78rem; line-height: 1.45; min-width: 9rem; z-index: 2; }}
.tooltip b {{ display: block; margin-bottom: .15rem; }}
.tooltip .row {{ display: flex; justify-content: space-between; gap: 1rem; font-variant-numeric: tabular-nums; }}
.table-view {{ margin-top: .6rem; font-size: .8rem; }}
.table-view summary {{ cursor: pointer; color: var(--ink-2); }}
table {{ border-collapse: collapse; width: 100%; margin-top: .4rem; font-variant-numeric: tabular-nums; }}
th, td {{ padding: .25rem .5rem; text-align: right; border-bottom: 1px solid var(--grid); font-weight: normal; }}
th[scope="row"], thead th:first-child {{ text-align: left; }}
td.gone {{ color: var(--ink-2); font-style: italic; }}
.sources {{ font-size: .82rem; color: var(--ink-2); }}
.sources ol {{ padding-left: 2.2rem; }} .sources li {{ margin-bottom: .35rem; }}
.sources li:target {{ background: var(--band); border-radius: 4px; }}
.sources code {{ font-size: .75rem; }}
.theme {{ position: fixed; top: .8rem; right: .8rem; background: var(--surface); color: var(--ink-2);
  border: 0; box-shadow: 0 0 0 1px var(--ring); border-radius: 999px; padding: .3rem .7rem; font-size: .75rem;
  cursor: pointer; }}
"""

PRINT_CSS = """
@page { size: A4; margin: 18mm 17mm 20mm;
  @bottom-center { content: counter(page); font: 9pt system-ui, sans-serif; color: #666666; } }
@page :first { @bottom-center { content: none; } }
@media print {
  body { background: none; font-size: 10.5pt; }
  main { max-width: none; padding: 0; }
  .theme, .hit, .crosshair, .tooltip { display: none; }
  header { padding-top: 30vh; break-after: page; }
  header h1 { font-size: 30pt; }
  section { break-before: page; }
  h2 { margin-top: 0; }
  figure { box-shadow: none; border: 1px solid #e7e7e7; break-inside: avoid; }
  .chart { break-inside: avoid; }
  .cite a { color: #666666; }
  p { orphans: 3; widows: 3; }
}
"""


def static_css() -> str:
    """The stylesheet with every variable replaced by its light value (for EPUB readers)."""
    values = tokens(dark=False)
    css = re.sub(r"var\(--([\w-]+)\)", lambda m: values[m.group(1)], BASE_CSS)
    return css + "\nfigure { background: #ffffff; }\n"


SCRIPT = """
document.querySelector('.theme').addEventListener('click', () => {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === 'dark'
    : matchMedia('(prefers-color-scheme: dark)').matches;
  root.dataset.theme = dark ? 'light' : 'dark';
});
document.querySelectorAll('figure.chart').forEach(fig => {
  const dataNode = fig.querySelector('.chart-data');
  if (!dataNode) return;
  const data = JSON.parse(dataNode.textContent);
  const svg = fig.querySelector('svg'), hit = fig.querySelector('.hit');
  const line = fig.querySelector('.crosshair'), tip = fig.querySelector('.tooltip');
  let turn = null;
  function show(t) {
    turn = Math.max(data.first, Math.min(data.last, t));
    const x = data.x0 + (turn - data.first) / Math.max(1, data.last - data.first) * data.w;
    line.setAttribute('x1', x); line.setAttribute('x2', x); line.setAttribute('visibility', 'visible');
    const rows = data.series.map(s => [s, s.values[turn]]).filter(r => r[1] !== undefined)
      .sort((a, b) => b[1] - a[1]);
    tip.innerHTML = '<b>Turn ' + turn + '</b>' + rows.map(([s, v]) =>
      '<div class="row"><span><span class="swatch c-' + s.cls + '"></span>' + s.name + '</span><span>'
      + Math.round(v).toLocaleString() + '</span></div>').join('');
    const box = svg.getBoundingClientRect(), fbox = fig.getBoundingClientRect();
    const px = box.left - fbox.left + x / svg.viewBox.baseVal.width * box.width;
    tip.hidden = false;
    tip.style.left = Math.min(px + 12, fig.clientWidth - tip.offsetWidth - 8) + 'px';
    tip.style.top = (box.top - fbox.top + 16) + 'px';
  }
  function hide() { line.setAttribute('visibility', 'hidden'); tip.hidden = true; }
  hit.addEventListener('pointermove', e => {
    const box = svg.getBoundingClientRect();
    const x = (e.clientX - box.left) / box.width * svg.viewBox.baseVal.width;
    show(Math.round(data.first + (x - data.x0) / data.w * (data.last - data.first)));
  });
  hit.addEventListener('pointerleave', hide);
  fig.tabIndex = 0;
  fig.addEventListener('keydown', e => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      show((turn ?? data.last) + (e.key === 'ArrowRight' ? 1 : -1)); e.preventDefault();
    } else if (e.key === 'Escape') hide();
  });
  fig.addEventListener('blur', hide);
});
"""


def swatch_css(slots: dict[int, str], resolve: bool = False) -> str:
    values = tokens(dark=False)
    rules = []
    for c in sorted(set(slots.values())):
        var = values[f"civ-{c}"] if resolve else f"var(--civ-{c})"
        rules.append(
            f".c-{c} {{ fill: {var}; background: {var}; }} .b-{c}, .l-{c} {{ stroke: {var}; }} "
            f".end-dot.l-{c} {{ fill: {var}; }}"
        )
    return "\n".join(rules)


class BookView:
    """The book's parts as XHTML-compatible fragments, shared by every output format.

    `cite_href` turns a cited ID into a link target: "#src-E0001" in one page,
    "sources.xhtml#src-E0001" in an EPUB.
    """

    def __init__(
        self,
        book: Book,
        log: EventLog,
        story: Story,
        maps: dict[int, SaveSnapshot],
        cite_href: Callable[[str], str] = lambda cid: f"#src-{cid}",
    ) -> None:
        self.book, self.log, self.story, self.maps, self.cite_href = book, log, story, maps, cite_href
        self.slots = assign_slots(log.players, story.protagonist)
        self.events = {e.id: e for e in log.events}
        self.facts = {f.id: f for f in story.facts}
        # Citations are numbered in order of first use, book-wide.
        self.numbers: dict[str, int] = {}
        for ch in book.chapters:
            for para in ch.paragraphs:
                for claim in para:
                    for cid in claim.cites:
                        self.numbers.setdefault(cid, len(self.numbers) + 1)

    # -- front matter ------------------------------------------------------------------

    def subtitle(self) -> str:
        g = self.log.game
        protagonist = next((p for p in self.log.players if p.slot == self.story.protagonist), None)
        parts = [f"{protagonist.civilization_name} under {protagonist.leader_name}"] if protagonist else []
        parts.append(f"turns 1-{g.turn - 1}")
        return " · ".join(parts)

    def settings(self) -> str:
        g = self.log.game

        def setting(value: str | None, prefix: str, suffix: str) -> str | None:
            return f"{humanize(value.removeprefix(prefix))} {suffix}".strip() if value else None

        return ", ".join(
            x
            for x in (
                f"{g.map_script} map" if g.map_script else None,
                setting(g.map_size, "MAPSIZE_", "size"),
                setting(g.game_speed, "GAMESPEED_", "speed"),
                setting(g.difficulty, "DIFFICULTY_", "difficulty"),
            )
            if x
        )

    def header(self) -> str:
        return (
            f"<header><h1>{escape(self.book.title)}</h1>"
            f'<p class="meta">{escape(self.subtitle())}<br/>{escape(self.settings())}</p></header>'
        )

    # -- body --------------------------------------------------------------------------

    def tooltip(self, cid: str) -> str:
        if cid in self.events:
            return f"Turn {self.events[cid].turn}: {self.events[cid].summary}"
        return self.facts[cid].text if cid in self.facts else cid

    def chapter(self, ch: WrittenChapter, noteref: bool = False) -> str:
        epub_type = ' epub:type="noteref"' if noteref else ""
        out = [f'<section id="ch{ch.number}"><h2><small>Chapter {ch.number}</small>{escape(ch.title)}</h2>']
        out.append(f'<p class="era-note">{escape(ch.era)}, turns {ch.turn_start}-{ch.turn_end}</p>')
        for para in ch.paragraphs:
            parts = []
            for claim in para:
                refs = ",".join(
                    f'<a href="{self.cite_href(cid)}"{epub_type} title="{escape(self.tooltip(cid))}">'
                    f"{self.numbers[cid]}</a>"
                    for cid in claim.cites
                )
                parts.append(f'{escape(claim.text)}<span class="cite">[{refs}]</span>')
            out.append("<p>" + " ".join(parts) + "</p>")
        snap = self.maps.get(ch.number)
        if snap:
            caption = f"The world at the end of the {ch.era} (turn {snap.game.turn - 1})."
            out.append(render_map(snap, self.log.players, self.slots, caption))
        out.append("</section>")
        return "\n".join(out)

    def numbers_section(self, interactive: bool) -> str:
        out = ['<section id="numbers"><h2><small>Appendix</small>The game in numbers</h2>']
        stats = {s.dataset: s for s in self.log.stats}
        for i, (dataset, title) in enumerate(CHARTS):
            if dataset in stats:
                out.append(
                    line_chart(stats[dataset], title, self.log, self.story, self.slots, f"chart{i}", interactive)
                )
        out.append("</section>")
        return "\n".join(out)

    def sources_section(self, endnotes: bool = False) -> str:
        section_type = ' epub:type="endnotes"' if endnotes else ""
        note_type = ' epub:type="endnote"' if endnotes else ""
        out = [
            f'<section id="sources" class="sources"{section_type}><h2><small>Appendix</small>Sources</h2>'
            "<p>Every statement in this book cites the events and facts below, which were read from the "
            "game's save files. Each entry shows where in the saves it was found.</p><ol>"
        ]
        for cid, n in self.numbers.items():
            if cid in self.events:
                e = self.events[cid]
                when = f"turns {e.turn_range[0]}-{e.turn_range[1]}" if e.turn_range else f"turn {e.turn}"
                out.append(
                    f'<li id="src-{cid}" value="{n}"{note_type}><b>{cid}</b> ({when}): {escape(e.summary)} '
                    f"<code>{escape(', '.join(e.sources))}</code></li>"
                )
            elif cid in self.facts:
                f = self.facts[cid]
                more = " ..." if len(f.sources) > 3 else ""
                out.append(
                    f'<li id="src-{cid}" value="{n}"{note_type}><b>{cid}</b>: {escape(f.text)} '
                    f"<code>{escape(', '.join(f.sources[:3]))}{more}</code></li>"
                )
        out.append("</ol></section>")
        return "\n".join(out)

    def contents(self, href: Callable[[str], str] = lambda anchor: f"#{anchor}") -> str:
        items = [(f"ch{ch.number}", ch.title) for ch in self.book.chapters]
        items += [("numbers", "The game in numbers"), ("sources", "Sources")]
        return "<ol>" + "".join(f'<li><a href="{href(a)}">{escape(t)}</a></li>' for a, t in items) + "</ol>"


def render_book(book: Book, log: EventLog, story: Story, maps: dict[int, SaveSnapshot], for_print: bool = False) -> str:
    """One self-contained HTML page. `for_print` lays it out for paper (used to make the PDF)."""
    view = BookView(book, log, story, maps)
    body = (
        []
        if for_print
        else ['<button class="theme" type="button" aria-label="Switch light or dark theme">Light / dark</button>']
    )
    body += [
        "<main>",
        view.header(),
        f'<nav aria-label="Contents">{view.contents()}</nav>',
        *(view.chapter(ch) for ch in book.chapters),
        view.numbers_section(interactive=not for_print),
        view.sources_section(),
        "</main>",
    ]
    script = "" if for_print else f"<script>{SCRIPT}</script>"
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
        f"<title>{escape(book.title)}</title>"
        f"<style>{token_css()}{BASE_CSS}{PRINT_CSS}{swatch_css(view.slots)}</style></head>"
        f"<body>{''.join(body)}{script}</body></html>\n"
    )
