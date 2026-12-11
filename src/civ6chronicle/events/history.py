"""Events recoverable from a single (the latest) save.

A save carries a lot of history, not just the current state:

* **Stat counters** (``GAME_SUMMARY``): who founded/captured/lost/destroyed a city,
  built a wonder, earned a great person, founded a pantheon or religion, and when.
* **Historic moments**: the game's timeline, with location and often a city name.
  Wonder, great-person, pantheon and religion moments correspond one-to-one with
  the counters, so each pair becomes one event with both sources.
* **The city register**: a chronological log of city records. The first record at a
  location is the founding; each later record there is a change of owner (a
  capture if a capture counter matches, otherwise a transfer such as a peace
  deal or loyalty flip). A later record with the *same* owner is a new city
  founded on the site of a lost one (the founding counter confirms this). A city
  whose latest record's owner no longer owns its tile was razed. Records with
  no matching counter are dated by the records around them, because the
  register is in time order.
* **War declarations**, with attacker, defender and turn.

Moments also name what they are about (which wonder, great person, religion,
pantheon belief, natural wonder...), and those names go into the event details.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable

from ..lookups import default_lookups
from ..model import City, Moment, SaveSnapshot
from .model import Event, EventType

ERA_SEQUENCE = [
    "Classical Era",
    "Medieval Era",
    "Renaissance Era",
    "Industrial Era",
    "Modern Era",
    "Atomic Era",
    "Information Era",
    "Future Era",
]
AGES = {
    "MOMENT_GAME_ERA_STARTED_WITH_NORMAL_AGE": "normal",
    "MOMENT_GAME_ERA_STARTED_WITH_DARK_AGE": "dark",
    "MOMENT_GAME_ERA_STARTED_WITH_GOLDEN_AGE": "golden",
    "MOMENT_GAME_ERA_STARTED_WITH_HEROIC_AGE": "heroic",
}


def history_events(snap: SaveSnapshot) -> list[Event]:
    used_moments: set[int] = set()
    events: list[Event] = []
    events += city_events(snap, used_moments)
    events += war_events(snap)
    events += counter_events(
        snap,
        "WONDER_BUILT",
        "TOTALWONDERSBUILT",
        lambda m: m.type.startswith("MOMENT_BUILDING_CONSTRUCTED") and m.type.endswith("_WONDER"),
        used_moments,
    )
    events += counter_events(
        snap,
        "GREAT_PERSON_EARNED",
        "GREATPEOPLEEARNED",
        lambda m: m.type.startswith("MOMENT_GREAT_PERSON_CREATED"),
        used_moments,
    )
    events += counter_events(
        snap,
        "PANTHEON_FOUNDED",
        "TOTALPANTHEONSFOUNDED",
        lambda m: m.type.startswith("MOMENT_PANTHEON_FOUNDED"),
        used_moments,
    )
    events += counter_events(
        snap,
        "RELIGION_FOUNDED",
        "TOTALRELIGIONSFOUNDED",
        lambda m: m.type.startswith("MOMENT_RELIGION_FOUNDED"),
        used_moments,
    )
    events += era_events(snap, used_moments)
    events += elimination_events(snap)
    events += moment_events(snap, used_moments)
    return events


# -- helpers -------------------------------------------------------------------


def stat_units(snap: SaveSnapshot, suffix: str) -> tuple[str, list[tuple[int, int]]]:
    """Expand an event-counter dataset into one (player, turn) per occurrence, in turn order."""
    for series in snap.stats:
        if series.dataset.endswith(suffix):
            units = [(p, t) for p, t, v in series.rows for _ in range(round(v))]
            return series.dataset, sorted(units, key=lambda u: (u[1], u[0]))
    return f"REPLAYDATASET_{suffix}", []


def _bracket(index: int, anchors: dict[int, int], last_turn: int) -> tuple[int, int]:
    """Turn range for a register record from the known turns of the records around it."""
    before = [t for i, t in anchors.items() if i < index]
    after = [t for i, t in anchors.items() if i > index]
    lo = max(before, default=1)
    hi = min(after, default=last_turn)
    return (min(lo, hi), max(lo, hi))


# -- cities ----------------------------------------------------------------------


def city_events(snap: SaveSnapshot, used_moments: set[int]) -> list[Event]:
    last_turn = snap.game.turn - 1
    records = sorted(snap.cities, key=lambda c: c.register_index or 0)
    by_location: dict[int, list[City]] = defaultdict(list)
    for rec in records:
        by_location[rec.location].append(rec)

    # Founding moments ("city built near a river", ...) name the city and its turn.
    founding_moments: dict[tuple[str, int], Moment] = {}
    for m in snap.moments:
        if m.type.startswith("MOMENT_CITY_BUILT") and m.city_name:
            founding_moments.setdefault((m.city_name, m.player), m)

    turns: dict[int, int] = {}  # register_index -> exact turn
    sources: dict[int, list[str]] = defaultdict(list)

    # Capture pairs: a "captured" row and a "lost" row on the same turn.
    cap_ds, captured = stat_units(snap, "TOTALCITIESCAPTURED")
    _, lost = stat_units(snap, "TOTALCITIESLOST")
    capture_pairs: list[tuple[int, int, int]] = []  # (turn, capturer, loser)
    losers_by_turn: dict[int, list[int]] = defaultdict(list)
    for p, t in lost:
        losers_by_turn[t].append(p)
    for p, t in captured:
        loser = losers_by_turn[t].pop(0) if losers_by_turn[t] else -1
        capture_pairs.append((t, p, loser))
    unused_pairs = list(capture_pairs)

    def take_pair(capturer: int | None, loser: int) -> tuple[int, int, int] | None:
        for pair in unused_pairs:
            if pair[1] == capturer and pair[2] in (loser, -1):
                unused_pairs.remove(pair)
                return pair
        return None

    # City-states' own cities are not in the register: one shows up only once a major
    # civilization takes it, as a first record that looks like a founding. A capture
    # from a player with no records, of a city with that player's name, is that.
    changes: list[tuple[City, City | None, str, int]] = []  # (record, previous record, kind, loser)
    in_register = {rec.owner for rec in records}
    names = {p.slot: p.civilization_name for p in snap.players}
    captured_firsts: set[int | None] = set()
    for recs in by_location.values():
        rec = recs[0]
        for pair in unused_pairs:
            turn, capturer, loser = pair
            if capturer == rec.owner and loser not in in_register and names.get(loser) == rec.name:
                unused_pairs.remove(pair)
                turns[rec.register_index] = turn
                sources[rec.register_index].append(f"stats:{cap_ds}@T{turn}")
                changes.append((rec, None, "capture", loser))
                captured_firsts.add(rec.register_index)
                break

    # 1. Foundings: k-th first record of a player <-> k-th "cities built" counter row.
    built_ds, built = stat_units(snap, "TOTALCITIESBUILT")
    built_by_player: dict[int, list[int]] = defaultdict(list)
    for p, t in built:
        built_by_player[p].append(t)
    firsts = [rs[0] for rs in by_location.values() if rs[0].register_index not in captured_firsts]
    refounds = [
        (prev, rec)
        for rs in by_location.values()
        for prev, rec in zip(rs, rs[1:], strict=False)
        if rec.owner == prev.owner
    ]
    foundings = sorted(firsts + [rec for _, rec in refounds], key=lambda c: c.register_index or 0)
    firsts_by_player: dict[int, list[City]] = defaultdict(list)
    for rec in foundings:
        firsts_by_player[rec.owner].append(rec)
    for player, recs in firsts_by_player.items():
        counter_turns = built_by_player.get(player, [])
        aligned = len(counter_turns) == len(recs)
        for i, rec in enumerate(recs):
            moment = founding_moments.get((rec.name, player))
            if moment:
                turns[rec.register_index] = moment.turn
                sources[rec.register_index].append(f"moment:{moment.id}")
            if aligned:
                turns.setdefault(rec.register_index, counter_turns[i])
                sources[rec.register_index].append(f"stats:{built_ds}@T{counter_turns[i]}")

    # 2. Changes of owner between records at one location.
    for recs in by_location.values():
        for prev, rec in zip(recs, recs[1:], strict=False):
            if rec.owner == prev.owner:
                continue  # refounded on the same site: handled as a founding
            pair = take_pair(rec.owner, prev.owner)
            if pair:
                turns[rec.register_index] = pair[0]
                sources[rec.register_index].append(f"stats:{cap_ds}@T{pair[0]}")
                changes.append((rec, prev, "capture", prev.owner))
            else:
                changes.append((rec, prev, "transfer", prev.owner))

    # Capital-captured moments confirm captures and add the turn if missing.
    for m in snap.moments:
        if m.type == "MOMENT_CITY_TRANSFERRED_FOREIGN_CAPITAL" and m.city_name:
            for rec, _prev, kind, _loser in changes:
                if kind == "capture" and rec.name == m.city_name and rec.owner == m.player:
                    sources[rec.register_index].append(f"moment:{m.id}")
                    used_moments.add(m.id)

    events: list[Event] = []
    anchors = dict(turns)

    def place(rec: City) -> tuple[int, tuple[int, int] | None]:
        if rec.register_index in turns:
            return turns[rec.register_index], None
        lo, hi = _bracket(rec.register_index or 0, anchors, last_turn)
        return lo, (None if lo == hi else (lo, hi))

    refounded = {rec.register_index: prev for prev, rec in refounds}
    for rec in foundings:
        turn, rng = place(rec)
        details = {"register_index": rec.register_index}
        prev = refounded.get(rec.register_index)
        if prev:
            details["refounded_on_site_of"] = prev.name
        events.append(
            Event(
                key=f"CITY_FOUNDED:{rec.location}:{rec.register_index}",
                turn=turn,
                turn_range=rng,
                type="CITY_FOUNDED",
                actors=[rec.owner],
                city=rec.name,
                x=rec.x,
                y=rec.y,
                details=details,
                sources=[f"register:{rec.register_index}", *sources[rec.register_index]],
            )
        )
        if prev:  # the earlier city on this site was lost some time before
            since, _ = place(prev)
            events.append(
                Event(
                    key=f"CITY_RAZED:{prev.location}:{prev.register_index}",
                    turn=since,
                    turn_range=(since, turn) if since < turn else None,
                    type="CITY_RAZED",
                    actors=[prev.owner],
                    city=prev.name,
                    x=prev.x,
                    y=prev.y,
                    details={"captured_first": False, "cause_unknown": True, "site_refounded_as": rec.name},
                    sources=[f"register:{prev.register_index}", f"register:{rec.register_index}"],
                )
            )

    kinds: dict[str, EventType] = {"capture": "CITY_CAPTURED", "transfer": "CITY_TRANSFERRED"}
    for rec, prev, kind, loser in changes:
        turn, rng = place(rec)
        details: dict = {"register_index": rec.register_index}
        if prev is None:
            details["first_record_after_capture"] = True
        actors = [rec.owner, loser]
        events.append(
            Event(
                key=f"{kinds[kind]}:{rec.location}:{rec.register_index}",
                turn=turn,
                turn_range=rng,
                type=kinds[kind],
                actors=actors,
                city=rec.name,
                x=rec.x,
                y=rec.y,
                details=details,
                sources=[
                    *([f"register:{prev.register_index}"] if prev else []),
                    f"register:{rec.register_index}",
                    *sources[rec.register_index],
                ],
            )
        )

    # 3. Razed: the latest record's owner no longer owns the city tile.
    destroyed_ds, destroyed = stat_units(snap, "TOTALCITIESDESTROYED")
    for recs in by_location.values():
        rec = recs[-1]
        if rec.tile_owner == rec.owner:
            continue
        razer = rec.tile_owner
        pair = take_pair(razer, rec.owner) if razer is not None else None
        srcs = [f"register:{rec.register_index}", f"map:tile:{rec.location}"]
        details = {"captured_first": pair is not None}
        if pair:
            turn, rng = pair[0], None
            srcs.append(f"stats:{cap_ds}@T{pair[0]}")
        else:
            # Razed some time after its last record.
            since, _ = place(rec)
            turn, rng = since, (since, last_turn)

        def in_window(t: int, turn: int = turn, rng: tuple[int, int] | None = rng) -> bool:
            return t == turn if rng is None else rng[0] <= t <= rng[1]

        unit = next(((p, t) for p, t in destroyed if p == rec.owner and in_window(t)), None)
        if unit:
            destroyed.remove(unit)
            srcs.append(f"stats:{destroyed_ds}@T{unit[1]}")
            if rng:
                turn, rng = unit[1], None
        events.append(
            Event(
                key=f"CITY_RAZED:{rec.location}:{rec.register_index}",
                turn=turn,
                turn_range=rng,
                type="CITY_RAZED",
                actors=[razer, rec.owner] if razer is not None else [rec.owner],
                city=rec.name,
                x=rec.x,
                y=rec.y,
                details=details,
                sources=srcs,
            )
        )
    return events


# -- wars ---------------------------------------------------------------------------


def war_events(snap: SaveSnapshot) -> list[Event]:
    return [
        Event(
            key=f"WAR_DECLARED:{w.turn}:{w.attacker}:{w.defender}",
            turn=w.turn,
            type="WAR_DECLARED",
            actors=[w.attacker, w.defender],
            sources=[f"wars@T{w.turn}"],
        )
        for w in snap.wars
    ]


# -- what a moment is about ------------------------------------------------------------

# Moment parameters worth naming, and the detail key each becomes on an event.
SUBJECT_KEYS = {
    "BUILDING": "wonder",
    "GREAT_PERSON_INDIVIDUAL": "great_person",
    "RELIGION": "religion",
    "OLD_RELIGION": "old_religion",
    "BELIEF": "belief",
    "FEATURE": "natural_wonder",
    "DISTRICT": "district",
    "UNIT": "unit",
    "IMPROVEMENT": "improvement",
    "RESOURCE": "resource",
    "TECHNOLOGY": "technology",
    "CIVIC": "civic",
    "GOVERNMENT": "government",
    "GOVERNOR": "governor",
    "PROJECT": "project",
    "GREAT_WORK": "great_work",
    "CONTINENT": "continent",
}


def subject_details(m: Moment) -> dict[str, str]:
    """English names of what a moment is about, e.g. {"wonder": "Pyramids"}.

    Player-named (custom) religions are left out: their name is not in the rules.
    """
    lookups = default_lookups()
    out: dict[str, str] = {}
    for key, type_name in m.subjects.items():
        detail = SUBJECT_KEYS.get(key)
        if detail is None or type_name.startswith("RELIGION_CUSTOM"):
            continue
        if detail == "wonder" and type_name not in lookups.wonders:
            detail = "building"
        if detail == "natural_wonder" and type_name not in lookups.natural_wonders:
            detail = "feature"
        out[detail] = lookups.name(type_name) or type_name
        if detail == "great_person" and type_name in lookups.great_person_classes:
            out["great_person_class"] = lookups.name(lookups.great_person_classes[type_name]) or ""
    if m.type.startswith("MOMENT_RELIGION_FOUNDED") and "great_person" in out:
        out["founder"] = out.pop("great_person")
        out.pop("great_person_class", None)
    return out


# -- counters paired with moments ---------------------------------------------------


def counter_events(
    snap: SaveSnapshot,
    event_type: EventType,
    counter: str,
    is_match: Callable[[Moment], bool],
    used_moments: set[int],
) -> list[Event]:
    dataset, units = stat_units(snap, counter)
    count: dict[tuple[int, int], int] = defaultdict(int)
    for p, t in units:
        count[(p, t)] += 1
    moments: dict[tuple[int, int], list[Moment]] = defaultdict(list)
    for m in snap.moments:
        if is_match(m):
            moments[(m.player, m.turn)].append(m)

    events = []
    for player, turn in sorted(set(count) | set(moments), key=lambda k: (k[1], k[0])):
        ms = moments.get((player, turn), [])
        for i in range(max(count.get((player, turn), 0), len(ms))):
            m = ms[i] if i < len(ms) else None
            srcs = []
            if i < count.get((player, turn), 0):
                srcs.append(f"stats:{dataset}@T{turn}")
            details: dict = {}
            if m:
                used_moments.add(m.id)
                srcs.append(f"moment:{m.id}")
                details["moment_type"] = m.type
                if m.type.endswith("FIRST_IN_WORLD"):
                    details["first_in_world"] = True
                if "PAST_ERA" in m.type:
                    details["from_past_era"] = True
                details.update(subject_details(m))
            events.append(
                Event(
                    key=f"{event_type}:{turn}:{player}:{i}",
                    turn=turn,
                    type=event_type,
                    actors=[player],
                    city=m.city_name if m else None,
                    x=m.x if m else None,
                    y=m.y if m else None,
                    details=details,
                    sources=srcs,
                )
            )
    return events


# -- eras -------------------------------------------------------------------------------


def era_events(snap: SaveSnapshot, used_moments: set[int]) -> list[Event]:
    by_turn: dict[int, list[Moment]] = defaultdict(list)
    for m in snap.moments:
        if m.type in AGES:
            by_turn[m.turn].append(m)
    events = []
    for n, turn in enumerate(sorted(by_turn)):
        ms = by_turn[turn]
        used_moments.update(m.id for m in ms)
        era = ERA_SEQUENCE[n] if n < len(ERA_SEQUENCE) else f"Era {n + 2}"
        events.append(
            Event(
                key=f"ERA_STARTED:{turn}",
                turn=turn,
                type="ERA_STARTED",
                actors=sorted({m.player for m in ms}),
                details={"era": era, "era_number": n + 2, "ages": {str(m.player): AGES[m.type] for m in ms}},
                sources=[f"moment:{m.id}" for m in ms],
            )
        )
    return events


# -- eliminations (single save: turn unknown) -------------------------------------------


SCORE_DATASET = "REPLAYDATASET_SCOREPERTURN"


def elimination_events(snap: SaveSnapshot) -> list[Event]:
    """Eliminated players, from a single save.

    * The game records every living player's score each turn. A player whose score
      history stops early was eliminated on the turn after its last record - this
      catches players who never founded a city (the Maori start at sea).
    * Otherwise, a player with no land or cities who once had a city was eliminated
      at some unknown turn. (No land yet is not the same as eliminated.)
    """
    last_turn = snap.game.turn - 1
    last_row: dict[int, int] = {}
    for series in snap.stats:
        if series.dataset == SCORE_DATASET:
            for p, t, _ in series.rows:
                last_row[p] = max(last_row.get(p, 0), t)
    _, built = stat_units(snap, "TOTALCITIESBUILT")
    had_city = {p for p, _ in built} | {c.owner for c in snap.cities}

    events = []
    for p in snap.players:
        if p.kind not in ("major", "city_state"):
            continue
        key = f"PLAYER_ELIMINATED:{p.slot}"
        if p.slot in last_row and last_row[p.slot] < last_turn - 1:
            t = last_row[p.slot]
            events.append(
                Event(
                    key=key,
                    turn=t + 1,
                    type="PLAYER_ELIMINATED",
                    actors=[p.slot],
                    details={"last_recorded_turn": t, "never_founded_a_city": p.slot not in had_city},
                    sources=[f"stats:{SCORE_DATASET} ends @T{t}"],
                )
            )
        elif p.alive is False and p.slot in had_city:
            events.append(
                Event(
                    key=key,
                    turn=1,
                    turn_range=(1, last_turn),
                    type="PLAYER_ELIMINATED",
                    actors=[p.slot],
                    sources=[f"players@T{snap.game.turn}"],
                )
            )
    return events


# -- remaining moments ---------------------------------------------------------------------


def moment_events(snap: SaveSnapshot, used_moments: set[int]) -> list[Event]:
    return [
        Event(
            key=f"MOMENT:{m.id}",
            turn=m.turn,
            type="MOMENT",
            actors=[m.player],
            city=m.city_name,
            x=m.x,
            y=m.y,
            details={"moment_type": m.type, "name": m.name, **subject_details(m)},
            sources=[f"moment:{m.id}"],
        )
        for m in snap.moments
        if m.id not in used_moments
    ]
