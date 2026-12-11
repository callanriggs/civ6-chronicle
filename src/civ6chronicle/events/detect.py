"""Build the event log for one game from its saves.

1. The latest save gives most of the history (see ``history.py``).
2. Each pair of consecutive saves adds state changes (see ``diff.py``) and
   narrows down when city-register records appeared.
3. Duplicates are merged, events are sorted chronologically and numbered
   E0001, E0002, ... Those IDs are what chapters cite.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

from ..model import Player, SaveSnapshot
from ..parse import parse_save
from .diff import TurnState, at_war, diff_events, register_windows
from .history import SUBJECT_KEYS, history_events
from .model import TYPE_ORDER, Event, EventLog

SUBJECT_DETAILS = {*SUBJECT_KEYS.values(), "building", "feature", "founder"}

# Wonders whose names read without "the" ("completed Stonehenge", not "the Stonehenge").
NO_ARTICLE = {
    "Angkor Wat", "Big Ben", "Broadway", "Chichen Itza", "Cristo Redentor", "Etemenanki", "Great Zimbabwe",
    "Hagia Sophia", "Huey Teocalli", "Jebel Barkal", "Kilwa Kisiwani", "Kotoku-in", "Machu Picchu",
    "Mont St. Michel", "Oxford University", "Petra", "St. Basil's Cathedral", "Stonehenge", "Torre de Belém",
    "Universidad de Salamanca",
}  # fmt: skip

CITY_TYPES = {"CITY_FOUNDED", "CITY_CAPTURED", "CITY_TRANSFERRED"}


class MixedGamesError(ValueError):
    """The saves given do not all belong to the same game."""


def game_signature(snap: SaveSnapshot) -> tuple:
    return tuple((p.slot, p.civilization, p.leader) for p in snap.players)


def load_snapshot(path: Path) -> SaveSnapshot:
    if path.suffix.lower() == ".json":
        return SaveSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
    return parse_save(path)


def detect_from_paths(paths: Iterable[Path], progress: Callable[[Path, SaveSnapshot], None] | None = None) -> EventLog:
    latest: SaveSnapshot | None = None
    signature = None
    states: dict[int, TurnState] = {}
    saves: dict[int, str] = {}
    for path in paths:
        snap = load_snapshot(path)
        sig = game_signature(snap) if snap.players else None  # a turn 1 save lists no players
        if signature is None:
            signature = sig
        elif sig is not None and sig != signature:
            raise MixedGamesError(f"{path.name} is from a different game than the saves before it")
        states[snap.game.turn] = TurnState.from_snapshot(snap)
        saves[snap.game.turn] = snap.source_file or path.name
        if latest is None or snap.game.turn >= latest.game.turn:
            latest = snap
        if progress:
            progress(path, snap)
    if latest is None:
        raise ValueError("no saves given")
    ordered = [states[t] for t in sorted(states)]
    return detect_events(latest, ordered, [saves[t] for t in sorted(saves)])


def detect_events(latest: SaveSnapshot, states: list[TurnState], saves: list[str] | None = None) -> EventLog:
    events = history_events(latest)
    diffs = [e for a, b in zip(states, states[1:], strict=False) for e in diff_events(a, b)]

    # Narrow city events with the turns their register records first appeared.
    windows = register_windows(states)
    for ev in events:
        idx = ev.details.get("register_index")
        if ev.type in CITY_TYPES and ev.turn_range and idx in windows:
            lo = max(ev.turn_range[0], windows[idx][0])
            hi = min(ev.turn_range[1], windows[idx][1])
            if lo <= hi:
                ev.turn, ev.turn_range = lo, (None if lo == hi else (lo, hi))
                ev.sources.append(f"register-window:T{windows[idx][0]}-T{windows[idx][1]}")

    # Prefer observed eliminations over "eliminated at some point".
    eliminated = {e.actors[0] for e in diffs if e.type == "PLAYER_ELIMINATED"}
    events = [e for e in events if not (e.type == "PLAYER_ELIMINATED" and e.actors[0] in eliminated)]

    # A war seen starting in a diff is usually already in the war records.
    recorded = [(set(e.actors), e.turn) for e in events if e.type == "WAR_DECLARED"]
    for ev in diffs:
        if ev.type == "WAR_DECLARED":
            lo, hi = ev.turn_range or (ev.turn, ev.turn)
            if any(pair == set(ev.actors) and lo - 1 <= t <= hi + 1 for pair, t in recorded):
                continue
        events.append(ev)

    unique: dict[str, Event] = {}
    for ev in events:
        unique.setdefault(ev.key, ev)
    events = sorted(unique.values(), key=lambda e: (e.turn, TYPE_ORDER[e.type], e.actors, e.key))

    players = {p.slot: p for p in latest.players}
    for n, ev in enumerate(events, start=1):
        ev.id = f"E{n:04d}"
        ev.summary = describe(ev, players)

    last = states[-1] if states else TurnState.from_snapshot(latest)
    slots = sorted(last.majors | last.city_states)
    ongoing = [(p, q) for i, p in enumerate(slots) for q in slots[i + 1 :] if at_war(last, p, q)]

    turns = [s.turn for s in states]
    notes = []
    if len(turns) < 2:
        notes.append(
            "Only one save: peace, alliances, suzerains, territory changes and exact elimination turns "
            "need consecutive saves."
        )
    else:
        gaps = [(a, b) for a, b in zip(turns, turns[1:], strict=False) if b - a > 1]
        notes.append(
            f"Saves cover turns {turns[0]}-{turns[-1]} ({len(turns)} saves). State changes before turn "
            f"{turns[0]} (peace, alliances, suzerains, territory) are not visible."
        )
        if gaps:
            notes.append(
                f"{len(gaps)} gaps between saves; events in gaps have a turn range: "
                + ", ".join(f"{a}->{b}" for a, b in gaps[:10])
            )

    return EventLog(
        game=latest.game,
        players=latest.players,
        saves=saves or [],
        turns_with_saves=turns,
        events=events,
        ongoing_wars=ongoing,
        notes=notes,
        stats=[s for s in latest.stats if s.kind == "per_turn"],
    )


# -- plain-English one-liners -----------------------------------------------------------


def describe(ev: Event, players: dict[int, Player]) -> str:
    def name(slot: int | None) -> str:
        if slot is None:
            return "nobody"
        p = players.get(slot)
        return p.civilization_name if p and p.civilization_name else f"Player {slot}"

    a = name(ev.actors[0]) if ev.actors else "Someone"
    b = name(ev.actors[1]) if len(ev.actors) > 1 else ""
    city = ev.city or "a city"
    in_city = f" in {ev.city}" if ev.city else ""
    d = ev.details
    first = ", the first in the world" if d.get("first_in_world") else ""

    match ev.type:
        case "CITY_FOUNDED":
            site = d.get("refounded_on_site_of")
            text = f"{a} founded {city}" + (f" on the site of the lost city of {site}." if site else ".")
        case "CITY_CAPTURED":
            loser = players.get(ev.actors[1]) if len(ev.actors) > 1 else None
            if loser and loser.kind == "city_state" and city == b:
                text = f"{a} captured {city}, the city of the city-state of {b}."
            else:
                text = f"{a} captured {city} from {b}."
        case "CITY_RAZED":
            if not b:
                text = f"{a} lost {city}; the city no longer exists." + (
                    f" {d['site_refounded_as']} was later founded on its site." if d.get("site_refounded_as") else ""
                )
            elif d.get("captured_first"):
                text = f"{a} captured and razed {city}, a city of {b}."
            else:
                text = f"{city}, a city of {b}, was razed; its land now belongs to {a}."
        case "CITY_TRANSFERRED":
            text = f"{city} passed from {b} to {a} without a recorded conquest (deal, loyalty or liberation)."
        case "WAR_DECLARED":
            text = f"War broke out between {a} and {b}." if d.get("direction_unknown") else f"{a} declared war on {b}."
        case "PEACE_MADE":
            text = f"{a} and {b} made peace."
        case "ALLIANCE_FORMED":
            text = f"{a} and {b} formed an alliance."
        case "ALLIANCE_ENDED":
            text = f"The alliance between {a} and {b} ended."
        case "FRIENDSHIP_DECLARED":
            text = f"{a} and {b} declared friendship."
        case "DENOUNCED":
            text = f"{a} denounced {b}."
        case "SUZERAIN_CHANGED":
            cs, new, old = name(d.get("city_state")), d.get("new"), d.get("old")
            text = (
                f"{name(new)} became suzerain of {cs}" + (f", replacing {name(old)}." if old is not None else ".")
                if new is not None
                else f"{name(old)} lost its suzerainty over {cs}."
            )
        case "WONDER_BUILT":
            wonder = d.get("wonder")
            what = (wonder if wonder in NO_ARTICLE else f"the {wonder}") if wonder else "a wonder"
            text = f"{a} completed {what}{in_city}."
        case "GREAT_PERSON_EARNED":
            if d.get("great_person"):
                kind = f", a {d['great_person_class']}" if d.get("great_person_class") else ""
                text = f"{a} earned {d['great_person']}{kind}{',' if kind and ev.city else ''}{in_city}."
            else:
                text = f"{a} earned a great person{in_city}."
        case "PANTHEON_FOUNDED":
            belief = f" ({d['belief']})" if d.get("belief") else ""
            text = f"{a} founded a pantheon{belief}{first}."
        case "RELIGION_FOUNDED":
            what = d.get("religion") or "a religion"
            by = f" through {d['founder']}" if d.get("founder") else ""
            text = f"{a} founded {what}{by}{first}."
        case "ERA_STARTED":
            ages = d.get("ages", {})
            special = [f"{name(int(s))} ({age} age)" for s, age in ages.items() if age != "normal"]
            text = f"The {d.get('era')} began." + (f" {', '.join(special)}." if special else "")
        case "TERRITORY_CHANGED":
            text = f"{a} took {d.get('tiles')} tiles from {b}."
        case "PLAYER_ELIMINATED":
            text = f"{a} was eliminated" + (" before founding a single city." if d.get("never_founded_a_city") else ".")
        case "MOMENT":
            about = [v for k, v in d.items() if k in SUBJECT_DETAILS]
            about_text = f" ({', '.join(about)})" if about else ""
            text = f"{a}: {d.get('name') or d.get('moment_type')}{about_text}{in_city}."
            mtype = d.get("moment_type", "")
            if mtype.endswith("SUZERAIN_FIRST_IN_WORLD"):
                # "First in world" here means the first suzerain that city-state ever had.
                text += " (the first suzerain this city-state ever had, not a world first)"
            elif mtype.endswith("FIRST_IN_WORLD") and "world" not in text.lower():
                text += " (the first in the world)"
            if "FIRST" in mtype and not mtype.endswith("IN_WORLD"):
                text += f" (a first for {a}, not for the world)"
        case _:
            text = f"{ev.type} ({a})."
    if ev.turn_range:
        text += f" (sometime in turns {ev.turn_range[0]}-{ev.turn_range[1]})"
    return text
