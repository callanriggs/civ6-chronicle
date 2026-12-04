"""Line charts of the game's stat history as inline SVG.

Following the data-viz method: one y-axis; 2px lines; hairline grid; a legend
always (two or more series), direct labels on at most four line ends (the
player's civilization and the leaders); a crosshair tooltip on hover (script in
the page); and a table view with every era-end value, so nothing depends on
color or hover alone. Eras are shown as alternating background bands.
"""

from __future__ import annotations

import json
from html import escape

from ..events.model import EventLog
from ..model import StatSeries
from ..story.model import Story

SVG_NS = "http://www.w3.org/2000/svg"

WIDTH, HEIGHT = 720, 300
PAD_L, PAD_R, PAD_T, PAD_B = 48, 110, 24, 34
MAX_DIRECT_LABELS = 4


def _nice_ticks(top: float, count: int = 4) -> list[float]:
    if top <= 0:
        return [0.0]
    raw = top / count
    mag = 10 ** len(str(int(raw))) / 10 if raw >= 1 else 1
    step = next(s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw)
    ticks, v = [], 0.0
    while v <= top + 1e-9:
        ticks.append(v)
        v += step
    if ticks[-1] < top:
        ticks.append(ticks[-1] + step)
    return ticks


def line_chart(
    series: StatSeries,
    title: str,
    log: EventLog,
    story: Story,
    slots: dict[int, str],
    chart_id: str,
    interactive: bool = True,
) -> str:
    """One chart. `interactive` adds the hover layer and folds the table away; static charts
    (print, EPUB) show the table instead."""
    majors = [p for p in log.players if p.kind == "major" and p.slot in slots]
    names = {p.slot: p.civilization_name or f"Player {p.slot}" for p in majors}
    last_turn = log.game.turn - 1
    data: dict[int, dict[int, float]] = {p.slot: {} for p in majors}
    for p, t, v in series.rows:
        if p in data and t <= last_turn:
            data[p][t] = v
    data = {p: d for p, d in data.items() if d}
    if not data:
        return ""
    top_value = max(max(d.values()) for d in data.values())
    ticks = _nice_ticks(top_value)
    y_max = ticks[-1] or 1
    plot_w, plot_h = WIDTH - PAD_L - PAD_R, HEIGHT - PAD_T - PAD_B
    first_turn = 1

    def sx(t: float) -> float:
        return PAD_L + (t - first_turn) / max(1, last_turn - first_turn) * plot_w

    def sy(v: float) -> float:
        return PAD_T + plot_h - v / y_max * plot_h

    out = [f'<figure class="chart" id="{chart_id}"><figcaption class="chart-title">{escape(title)}</figcaption>']
    # Legend first (always present for two or more series).
    order = sorted(data, key=lambda p: (slots[p] if slots[p].isdigit() else "9", p))
    out.append(
        '<ul class="legend">'
        + "".join(f'<li><span class="swatch c-{slots[p]}"></span>{escape(names[p])}</li>' for p in order)
        + "</ul>"
    )
    out.append(f'<svg xmlns="{SVG_NS}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{escape(title)} by turn">')

    # Era bands and names.
    for i, ch in enumerate(story.chapters):
        x0, x1 = sx(max(ch.turn_start, first_turn)), sx(min(ch.turn_end + 1, last_turn))
        if i % 2:
            out.append(
                f'<rect class="era-band" x="{x0:.1f}" y="{PAD_T}" width="{max(0, x1 - x0):.1f}" height="{plot_h}"/>'
            )
        if x1 - x0 > 40:
            out.append(f'<text class="era-label" x="{x0 + 4:.1f}" y="{PAD_T + 11}">{escape(ch.era)}</text>')

    # Grid and axes.
    for v in ticks:
        y = sy(v)
        out.append(f'<line class="grid" x1="{PAD_L}" x2="{PAD_L + plot_w}" y1="{y:.1f}" y2="{y:.1f}"/>')
        out.append(f'<text class="tick" x="{PAD_L - 6}" y="{y + 3.5:.1f}" text-anchor="end">{v:,.0f}</text>')
    out.append(f'<line class="axis" x1="{PAD_L}" x2="{PAD_L + plot_w}" y1="{sy(0):.1f}" y2="{sy(0):.1f}"/>')
    for t in _nice_ticks(last_turn, 6):
        if 1 <= t <= last_turn:
            out.append(
                f'<text class="tick" x="{sx(t):.1f}" y="{HEIGHT - PAD_B + 16}" text-anchor="middle">{t:.0f}</text>'
            )
    out.append(f'<text class="tick" x="{PAD_L + plot_w}" y="{HEIGHT - 4}" text-anchor="end">turn</text>')

    # Lines.
    for p in order:
        pts = sorted(data[p].items())
        d = "M" + "L".join(f"{sx(t):.1f} {sy(v):.1f}" for t, v in pts)
        out.append(f'<path class="line l-{slots[p]}" d="{d}"><title>{escape(names[p])}</title></path>')

    # Direct labels on at most four line ends: the player first, then the leaders at the end.
    end = {p: sorted(data[p].items())[-1] for p in order}
    protagonist = story.protagonist
    ranked = sorted(order, key=lambda p: -end[p][1])
    chosen = ([protagonist] if protagonist in end else []) + [p for p in ranked if p != protagonist]
    chosen = chosen[:MAX_DIRECT_LABELS]
    placed: list[float] = []
    for p in sorted(chosen, key=lambda p: -end[p][1]):
        t, v = end[p]
        y = sy(v)
        while any(abs(y - q) < 12 for q in placed):  # nudge apart to avoid collisions
            y += 12
        placed.append(y)
        out.append(f'<circle class="end-dot l-{slots[p]}" cx="{sx(t):.1f}" cy="{sy(v):.1f}" r="4"/>')
        out.append(f'<text class="direct-label" x="{sx(t) + 8:.1f}" y="{y + 4:.1f}">{escape(names[p])} {v:,.0f}</text>')

    # Hover layer (crosshair + tooltip are driven by the page script).
    if interactive:
        out.append(f'<line class="crosshair" x1="0" x2="0" y1="{PAD_T}" y2="{PAD_T + plot_h}" visibility="hidden"/>')
        out.append(f'<rect class="hit" x="{PAD_L}" y="{PAD_T}" width="{plot_w}" height="{plot_h}"/>')
    out.append("</svg>")
    payload = {
        "x0": PAD_L,
        "w": plot_w,
        "first": first_turn,
        "last": last_turn,
        "series": [{"name": names[p], "cls": slots[p], "values": data[p]} for p in order],
    }
    if interactive:
        out.append(f'<script type="application/json" class="chart-data">{json.dumps(payload)}</script>')
        out.append('<div class="tooltip" hidden="hidden"></div>')

    # Table view: value at the end of each era.
    head = "".join(f"<th>{escape(ch.era)}<br/><small>turn {ch.turn_end}</small></th>" for ch in story.chapters)
    rows = []
    for p in order:
        cells = []
        for ch in story.chapters:
            known = [t for t in data[p] if t <= ch.turn_end]
            if not known:
                cells.append("<td>-</td>")
            elif max(data[p]) < min(ch.turn_end, last_turn) - 1:  # the record stopped: eliminated
                cells.append('<td class="gone">eliminated</td>')
            else:
                cells.append(f"<td>{data[p][max(known)]:,.0f}</td>")
        rows.append(
            f'<tr><th scope="row"><span class="swatch c-{slots[p]}"></span>{escape(names[p])}</th>'
            + "".join(cells)
            + "</tr>"
        )
    table = f"<table><thead><tr><th></th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    if interactive:
        out.append(f'<details class="table-view"><summary>Table view</summary>{table}</details>')
    else:
        out.append(f'<div class="table-view">{table}</div>')
    out.append("</figure>")
    return "\n".join(out)
