"""Draw a political map of the world at one turn as SVG.

Civ VI maps are rows of pointy-top hexagons; odd rows are shifted half a hex to
the right, and row 0 is the southern edge, so rows are flipped to put north at
the top. Tiles of the same kind are merged into one SVG path each, which keeps
a 4,500-tile map small. Borders are drawn on the edges between different owners.
Because many civilizations share one map, color never carries identity alone:
every territory and city is labeled.
"""

from __future__ import annotations

import math
from collections import defaultdict
from html import escape

from ..model import Player, SaveSnapshot

SVG_NS = "http://www.w3.org/2000/svg"

SIZE = 6.0  # hex radius in SVG units
W = math.sqrt(3) * SIZE  # hex width
ROW = 1.5 * SIZE  # vertical distance between rows
CITY_FONT, TERRITORY_FONT = 6.0, 8.5  # label sizes in SVG units, as set in the page's CSS
CORNERS = [(math.cos(math.radians(a)) * SIZE, math.sin(math.radians(a)) * SIZE) for a in (30, 90, 150, 210, 270, 330)]
# Neighbor direction -> the two corners of the shared edge (corner indexes into CORNERS; y grows downward).
EDGE = {"E": (5, 0), "SE": (0, 1), "SW": (1, 2), "W": (2, 3), "NW": (3, 4), "NE": (4, 5)}


def center(x: int, y: int, height: int) -> tuple[float, float]:
    row = height - 1 - y  # north at the top
    return W * (x + 0.5 * (y % 2)) + W / 2, ROW * row + SIZE


def neighbor(x: int, y: int, direction: str, width: int, height: int) -> tuple[int, int] | None:
    odd = y % 2
    dx, dy = {
        "E": (1, 0),
        "W": (-1, 0),
        "NE": (odd, 1),
        "NW": (odd - 1, 1),  # north = y + 1
        "SE": (odd, -1),
        "SW": (odd - 1, -1),
    }[direction]
    nx, ny = (x + dx) % width, y + dy  # the world wraps east-west
    return (nx, ny) if 0 <= ny < height else None


def hex_path(cx: float, cy: float) -> str:
    pts = [(cx + dx, cy + dy) for dx, dy in CORNERS]
    return "M" + "L".join(f"{px:.1f} {py:.1f}" for px, py in pts) + "Z"


def terrain_class(terrain: str | None) -> str:
    t = terrain or ""
    if t in ("TERRAIN_OCEAN",):
        return "ocean"
    if t in ("TERRAIN_COAST",):
        return "coast"
    if t.endswith("_MOUNTAIN"):
        return "mountain"
    return "land"


CROP_MARGIN = 4  # hexes of context around the known world
MIN_CROP_FRACTION = 0.35  # never zoom in further than this share of the map's width


def view_box(owned: dict[int, list[tuple[float, float]]], width: int, height: int) -> tuple[float, ...]:
    """Crop to the land civilizations hold, plus a margin, keeping the map's proportions.

    Falls back to the whole map when territory spans most of it (or wraps around
    the east-west edge, which would make a crop misleading).
    """
    full_w, full_h = W * (width + 0.5) + W / 2, ROW * (height - 1) + 2 * SIZE
    pts = [p for ps in owned.values() for p in ps]
    if not pts:
        return 0.0, 0.0, full_w, full_h
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    if x1 - x0 > 0.8 * full_w:
        return 0.0, 0.0, full_w, full_h
    margin = CROP_MARGIN * W
    x0, x1, y0, y1 = x0 - margin, x1 + margin, y0 - margin, y1 + margin
    # Keep the full map's aspect ratio and a minimum size, centred on the territory.
    w = max(x1 - x0, (y1 - y0) * full_w / full_h, MIN_CROP_FRACTION * full_w)
    h = w * full_h / full_w
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    vx = min(max(cx - w / 2, 0), full_w - w)
    vy = min(max(cy - h / 2, 0), full_h - h)
    return vx, vy, min(w, full_w), min(h, full_h)


def live_cities(snap: SaveSnapshot) -> list:
    latest = {c.location: c for c in sorted(snap.cities, key=lambda c: c.register_index or 0)}
    return [c for c in latest.values() if c.tile_owner == c.owner]


def render_map(snap: SaveSnapshot, players: list[Player], slots: dict[int, str], caption: str) -> str:
    m = snap.map
    if not m or not m.tiles:
        return ""
    width, height = m.width, m.height
    owner_of = {(t.x, t.y): t.owner for t in m.tiles}
    names = {p.slot: p.civilization_name or f"Player {p.slot}" for p in players}

    terrain_paths: dict[str, list[str]] = defaultdict(list)
    owner_paths: dict[int, list[str]] = defaultdict(list)
    owned: dict[int, list[tuple[float, float]]] = defaultdict(list)
    borders: dict[int, list[str]] = defaultdict(list)
    for t in m.tiles:
        cx, cy = center(t.x, t.y, height)
        path = hex_path(cx, cy)
        terrain_paths[terrain_class(t.terrain)].append(path)
        if t.owner is None or t.owner not in slots:
            continue
        owner_paths[t.owner].append(path)
        owned[t.owner].append((cx, cy))
        for direction, (a, b) in EDGE.items():
            n = neighbor(t.x, t.y, direction, width, height)
            if n is None or owner_of.get(n) != t.owner:
                (ax, ay), (bx, by) = CORNERS[a], CORNERS[b]
                # Inset the border slightly so neighbors' borders sit side by side.
                k = 0.86
                borders[t.owner].append(f"M{cx + ax * k:.1f} {cy + ay * k:.1f}L{cx + bx * k:.1f} {cy + by * k:.1f}")

    vx, vy, vw, vh = view_box(owned, width, height)
    out = [
        f'<figure class="map"><svg xmlns="{SVG_NS}" viewBox="{vx:.0f} {vy:.0f} {vw:.0f} {vh:.0f}" role="img" '
        f'aria-label="{escape(caption)}">'
    ]
    for cls in ("ocean", "coast", "land", "mountain"):
        if terrain_paths[cls]:
            out.append(f'<path class="t-{cls}" d="{"".join(terrain_paths[cls])}"/>')
    for owner, paths in owner_paths.items():
        out.append(
            f'<path class="own c-{slots[owner]}" d="{"".join(paths)}"><title>{escape(names[owner])}</title></path>'
        )
    for owner, segs in borders.items():
        out.append(f'<path class="border b-{slots[owner]}" d="{"".join(segs)}"/>')

    # Cities: a dot and a name.
    cities = [c for c in live_cities(snap) if c.x is not None and c.y is not None]
    city_points = [center(c.x, c.y, height) for c in cities]
    for c, (cx, cy) in zip(cities, city_points, strict=True):
        out.append(f'<circle class="city" cx="{cx:.1f}" cy="{cy:.1f}" r="2.6"><title>{escape(c.name)}</title></circle>')
        out.append(f'<text class="city-label" x="{cx:.1f}" y="{cy - 4.5:.1f}">{escape(c.name)}</text>')

    # Territory labels: civilization name at the owned tile nearest the territory's center
    # whose label box overlaps no city's dot or name and no other territory label.
    # (City-states' cities are not in the city register, so their territory label is their name.)
    Box = tuple[float, float, float, float]

    def text_box(x: float, baseline: float, text: str, size: float, per_char: float) -> Box:
        half = len(text) * size * per_char / 2
        return (x - half, baseline - size * 0.8, x + half, baseline + size * 0.25)

    def overlaps(a: Box, b: Box, gap: float = 1.0) -> bool:
        return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap

    taken: list[Box] = []
    for c, (cx, cy) in zip(cities, city_points, strict=True):
        taken.append((cx - 3, cy - 3, cx + 3, cy + 3))
        taken.append(text_box(cx, cy - 4.5, c.name, CITY_FONT, 0.56))

    for owner, pts in owned.items():
        if len(pts) < 3:
            continue
        kind = "cs" if slots[owner] == "city_state" else "civ"
        label = names[owner]
        size, per_char = (CITY_FONT, 0.68) if kind == "cs" else (TERRITORY_FONT, 0.74)
        mx, my = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        boxes = {p: text_box(p[0], p[1] + 9, label, size, per_char) for p in pts}
        clear = [p for p in pts if not any(overlaps(boxes[p], t) for t in taken)]
        if clear:
            lx, ly = min(clear, key=lambda p: (p[0] - mx) ** 2 + (p[1] - my) ** 2)
        else:  # a small territory crowded by its city: label it just below
            lx, ly = mx, max(p[1] for p in pts) + SIZE * 0.6
        taken.append(text_box(lx, ly + 9, label, size, per_char))
        out.append(f'<text class="terr-label terr-{kind}" x="{lx:.1f}" y="{ly + 9:.1f}">{escape(label)}</text>')

    out.append(f"</svg><figcaption>{escape(caption)}</figcaption></figure>")
    return "\n".join(out)
