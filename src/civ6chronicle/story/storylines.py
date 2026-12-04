"""Group events into storylines: threads a chapter can follow across turns and eras.

* **Wars.** Each declaration starts a war between two players. It ends at an
  observed peace, or by the next declaration between the same pair, or it is
  still going at the last save. Wars declared within a couple of turns of each
  other that share a participant are one conflict. Captures, razings, transfers
  and land changes between the sides during the war belong to it.
* **Faith, wonders, city-states, firsts.** One thread each for the whole game.
* **Civilizations.** One arc per major civilization: its own important deeds,
  the cities it lost and its golden and dark ages.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..events.model import Event, EventLog
from .model import Storyline

WAR_EFFECTS = {"CITY_CAPTURED", "CITY_RAZED", "CITY_TRANSFERRED", "TERRITORY_CHANGED", "PEACE_MADE", "DENOUNCED"}
CONFLICT_GAP = 2  # declarations this many turns apart sharing a participant are one conflict


@dataclass
class _War:
    declaration: Event
    pair: frozenset[int]
    start: int
    end: int | None
    end_known: bool
    events: list[Event] = field(default_factory=list)


class Namer:
    def __init__(self, log: EventLog) -> None:
        self.players = {p.slot: p for p in log.players}

    def __call__(self, slot: int | None) -> str:
        p = self.players.get(slot) if slot is not None else None
        return p.civilization_name if p and p.civilization_name else f"Player {slot}"

    def join(self, slots: list[int]) -> str:
        names = [self(s) for s in slots]
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]

    def kind(self, slot: int) -> str | None:
        p = self.players.get(slot)
        return p.kind if p else None


def build_storylines(log: EventLog, importance: dict[str, int]) -> list[Storyline]:
    name = Namer(log)
    last_turn = log.game.turn - 1
    lines = war_storylines(log, importance, name, last_turn)
    lines += thread_storylines(log, importance, name, last_turn)
    lines += civilization_storylines(log, importance, name, last_turn)
    lines.sort(key=lambda s: (s.turn_start, -s.importance, s.title))
    for n, line in enumerate(lines, start=1):
        line.id = f"S{n:03d}"
    return lines


# -- wars -----------------------------------------------------------------------------------


def war_storylines(log: EventLog, importance: dict[str, int], name: Namer, last_turn: int) -> list[Storyline]:
    first_save = log.turns_with_saves[0] if log.turns_with_saves else last_turn
    ongoing = {frozenset(p) for p in log.ongoing_wars}
    declarations = [e for e in log.events if e.type == "WAR_DECLARED"]
    peace = [e for e in log.events if e.type == "PEACE_MADE"]

    wars: list[_War] = []
    for i, dec in enumerate(declarations):
        pair = frozenset(dec.actors)
        next_dec = next((d for d in declarations[i + 1 :] if frozenset(d.actors) == pair and d.turn > dec.turn), None)
        made_peace = next((p for p in peace if frozenset(p.actors) == pair and p.turn >= dec.turn), None)
        if made_peace and (next_dec is None or made_peace.turn <= next_dec.turn):
            end, known = made_peace.turn, True
        elif next_dec:
            end, known = next_dec.turn, False  # peace came some time before the next declaration
        elif pair in ongoing:
            end, known = None, True
        else:  # no peace seen while we had saves, so it ended before the first one
            end, known = max(dec.turn, first_save), False
        wars.append(_War(dec, pair, dec.turn, end, known, [dec]))

    for war in wars:
        hi = war.end if war.end is not None else last_turn
        for ev in log.events:
            if ev.type in WAR_EFFECTS and war.start <= ev.turn <= hi and set(ev.actors[:2]) == set(war.pair):
                war.events.append(ev)

    # Merge declarations made together into conflicts (union-find over wars).
    parent = list(range(len(wars)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(wars):
        for j in range(i + 1, len(wars)):
            b = wars[j]
            if b.start - a.start > CONFLICT_GAP:
                break
            if a.pair & b.pair:
                parent[find(j)] = find(i)
    groups: dict[int, list[_War]] = defaultdict(list)
    for i, war in enumerate(wars):
        groups[find(i)].append(war)

    lines = []
    for group in groups.values():
        actors = sorted({a for w in group for a in w.pair}, key=lambda a: (name.kind(a) != "major", a))
        majors = [a for a in actors if name.kind(a) == "major"]
        if not majors:
            continue
        events = sorted({e.id: e for w in group for e in w.events}.values(), key=lambda e: (e.turn, e.id))
        # The wars between major civilizations set the conflict's dates; city-states' side wars don't.
        core = [w for w in group if all(name.kind(a) == "major" for a in w.pair)] or group
        start = min(w.start for w in group)
        ends = [w.end for w in core]
        end = None if any(e is None for e in ends) else max(e for e in ends if e is not None)
        known = all(w.end_known for w in core)
        effects = [e for e in events if e.type in ("CITY_CAPTURED", "CITY_RAZED", "CITY_TRANSFERRED")]
        score = max(importance.get(e.id, 0) for e in events) + 5 * len(effects) + (5 if len(majors) >= 2 else 0)

        if len(actors) == 2:
            title = f"War between {name(actors[0])} and {name(actors[1])}"
        else:
            minors = len(actors) - len(majors)
            title = f"War of {name.join(majors)}" + (
                f" and {minors} city-state{'s' if minors > 1 else ''}" if minors else ""
            )
        attacks = "; ".join(
            f"{name(w.declaration.actors[0])} declared war on {name(w.declaration.actors[1])}" for w in group[:4]
        ) + ("; ..." if len(group) > 4 else "")
        outcome = [e.summary.split(" (sometime")[0] for e in effects[:5]]
        if end is None:
            ending = "Still at war at the last save."
        elif known:
            ending = f"Peace by turn {end}."
        else:
            ending = f"No peace treaty is recorded; the war was over by turn {end}."
        summary = f"From turn {start}: {attacks}. " + (" ".join(outcome) + " " if outcome else "") + ending
        lines.append(
            Storyline(
                id="",
                kind="war",
                title=f"{title} (turn {start})",
                actors=actors,
                turn_start=start,
                turn_end=end,
                end_known=known,
                importance=min(100, score),
                events=[e.id for e in events],
                summary=summary,
            )
        )
    return lines


# -- game-wide threads ------------------------------------------------------------------------


def _thread(
    kind: str, title: str, events: list[Event], importance: dict[str, int], summary: str, last_turn: int
) -> Storyline | None:
    if not events:
        return None
    top = sorted((importance.get(e.id, 0) for e in events), reverse=True)
    return Storyline(
        id="",
        kind=kind,
        title=title,  # type: ignore[arg-type]
        actors=sorted({a for e in events for a in e.actors[:1]}),
        turn_start=events[0].turn,
        turn_end=last_turn,
        importance=min(100, (top[0] + sum(top[:5]) // 5) // 2 + min(20, len(events))),
        events=[e.id for e in events],
        summary=summary,
    )


def _tally(events: list[Event], name: Namer) -> str:
    counts = Counter(e.actors[0] for e in events if e.actors)
    return ", ".join(f"{name(p)} {n}" for p, n in counts.most_common())


def thread_storylines(log: EventLog, importance: dict[str, int], name: Namer, last_turn: int) -> list[Storyline]:
    ev = log.events

    def moment(e: Event, *words: str) -> bool:
        mt = e.details.get("moment_type", "")
        return e.type == "MOMENT" and any(w in mt for w in words)

    faith = [
        e
        for e in ev
        if e.type in ("PANTHEON_FOUNDED", "RELIGION_FOUNDED")
        or moment(e, "RELIGION", "INQUISITION", "BELIEF", "HOLY_SITE")
    ]
    pantheons = [e for e in faith if e.type == "PANTHEON_FOUNDED"]
    religions = [e for e in faith if e.type == "RELIGION_FOUNDED"]
    wonders = [e for e in ev if e.type == "WONDER_BUILT"]
    city_states = [e for e in ev if e.type == "SUZERAIN_CHANGED" or moment(e, "SUZERAIN", "ENVOY", "LEVIED")]
    firsts = [
        e
        for e in ev
        if (e.details.get("first_in_world") or e.details.get("moment_type", "").endswith("FIRST_IN_WORLD"))
        and importance.get(e.id, 0) >= 25
    ]

    candidates = [
        _thread(
            "faith",
            "Gods and prophets",
            faith,
            importance,
            f"{len(pantheons)} pantheons ({_tally(pantheons, name)}) and {len(religions)} religions "
            f"({_tally(religions, name)})."
            if religions or pantheons
            else "Religious events.",
            last_turn,
        ),
        _thread(
            "wonders",
            "Wonders of the world",
            wonders,
            importance,
            f"{len(wonders)} wonders: {_tally(wonders, name)}.",
            last_turn,
        ),
        _thread(
            "city_states",
            "The city-states",
            city_states,
            importance,
            f"Envoys, levies and suzerainty: {_tally(city_states, name)}.",
            last_turn,
        ),
        _thread(
            "firsts",
            "First in the world",
            firsts,
            importance,
            f"{len(firsts)} world firsts: {_tally(firsts, name)}.",
            last_turn,
        ),
    ]
    return [c for c in candidates if c]


# -- civilizations ----------------------------------------------------------------------------


def civilization_storylines(log: EventLog, importance: dict[str, int], name: Namer, last_turn: int) -> list[Storyline]:
    lines = []
    for p in log.players:
        if p.kind != "major":
            continue
        slot = p.slot
        mine = []
        for e in log.events:
            leads = e.actors and e.actors[0] == slot
            victim = slot in e.actors[1:] and e.type in (
                "CITY_CAPTURED",
                "CITY_RAZED",
                "CITY_TRANSFERRED",
                "PLAYER_ELIMINATED",
            )
            age = e.type == "ERA_STARTED" and e.details.get("ages", {}).get(str(slot), "normal") != "normal"
            if (leads and importance.get(e.id, 0) >= 40) or victim or age or (leads and e.type == "CITY_FOUNDED"):
                mine.append(e)
        if not mine:
            continue

        def count(t: str, role: int = 0, evs: list[Event] = mine, slot: int = slot) -> int:
            return sum(1 for e in evs if e.type == t and len(e.actors) > role and e.actors[role] == slot)

        ages = [f"{e.details['era']}: {e.details['ages'][str(slot)]}" for e in mine if e.type == "ERA_STARTED"]
        eliminated = any(e.type == "PLAYER_ELIMINATED" for e in mine)
        parts = [f"Founded {count('CITY_FOUNDED')} cities"]
        if count("CITY_CAPTURED"):
            parts.append(f"captured {count('CITY_CAPTURED')}")
        razed = sum(1 for e in mine if e.type == "CITY_RAZED" and len(e.actors) > 1 and e.actors[0] == slot)
        if razed:
            parts.append(f"razed {razed}")
        lost = count("CITY_CAPTURED", 1) + count("CITY_RAZED", 1) + count("CITY_TRANSFERRED", 1)
        if lost:
            parts.append(f"lost {lost}")
        wonders = sum(1 for e in log.events if e.type == "WONDER_BUILT" and e.actors[0] == slot)
        if wonders:
            parts.append(f"built {wonders} wonders")
        summary = (
            ", ".join(parts)
            + "."
            + (f" Ages: {'; '.join(ages)}." if ages else "")
            + (" Eliminated." if eliminated else "")
        )
        leader = f" under {p.leader_name}" if p.leader_name else ""
        top = sorted((importance.get(e.id, 0) for e in mine), reverse=True)
        lines.append(
            Storyline(
                id="",
                kind="civilization",
                title=f"{name(slot)}{leader}",
                actors=[slot],
                turn_start=mine[0].turn,
                turn_end=mine[-1].turn if eliminated else last_turn,
                importance=min(100, sum(top[:5]) // 5 + 10),
                events=[e.id for e in mine],
                summary=summary,
            )
        )
    return lines
