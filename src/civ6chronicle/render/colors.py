"""One fixed color per civilization, used on every map and chart.

The categorical palette and its order come from the data-viz reference palette,
validated for color-vision deficiency (adjacent pairs) in light and dark mode.
The player's civilization takes slot 1; the others follow in player-slot order.
Past eight major civilizations, the rest share a neutral gray (with labels),
never a generated ninth hue. City-states, Free Cities and barbarians are neutral.
"""

from __future__ import annotations

from ..model import Player

LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]

NEUTRAL = {  # role -> (light, dark)
    "city_state": ("#8a8a8a", "#7a7a7a"),
    "other_major": ("#a6a6a6", "#5e5e5e"),
    "free_cities": ("#5c5c5c", "#9a9a9a"),
    "barbarian": ("#3d3d3d", "#b5b5b5"),
}


def assign_slots(players: list[Player], protagonist: int | None) -> dict[int, str]:
    """Player slot -> CSS class suffix ('1'..'8', or a neutral role)."""
    majors = sorted((p.slot for p in players if p.kind == "major"), key=lambda s: (s != protagonist, s))
    out: dict[int, str] = {}
    for i, slot in enumerate(majors):
        out[slot] = str(i + 1) if i < len(LIGHT) else "other_major"
    for p in players:
        if p.kind != "major":
            out[p.slot] = p.kind
    return out
