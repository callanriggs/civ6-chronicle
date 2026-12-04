"""Split the game into chapters (one per era) and gather what each chapter covers.

Facts are citable statements that no single event makes: standings at the end
of an era, changes in who leads the score, how many cities each civilization
held, and tallies of the many small events (battles, great people...) that are
too minor to cite one by one.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict

from ..events.model import Event, EventLog
from .model import Chapter, Fact, Storyline
from .storylines import Namer

KEY_EVENT_MIN = 50  # always covered
KEY_EVENT_BUDGET = 40  # topped up to this many by importance
KEY_EVENT_MAX = 80
CHAPTER_STORYLINES = 10
LEAD_MIN_TURNS = 5  # a change of leader must last this long to count

STANDINGS = [
    ("REPLAYDATASET_SCOREPERTURN", "score"),
    ("REPLAYDATASET_SCIENCEPERTURN", "science per turn"),
    ("REPLAYDATASET_CULTURE", "culture per turn"),
    ("REPLAYDATASET_FAITHPERTURN", "faith per turn"),
    ("REPLAYDATASET_TOTALGOLD", "gold"),
]
TALLIES = [
    (
        "battles fought",
        lambda e: (
            e.type == "MOMENT"
            and ("BATTLE" in e.details.get("moment_type", "") or "SHIP_SUNK" in e.details.get("moment_type", ""))
        ),
    ),
    ("great people earned", lambda e: e.type == "GREAT_PERSON_EARNED"),
    ("cities founded", lambda e: e.type == "CITY_FOUNDED"),
    ("wonders built", lambda e: e.type == "WONDER_BUILT"),
]


class Series:
    """A per-turn stat: value of each player at (or just before) any turn."""

    def __init__(self, rows: list[tuple[int, int, float]]) -> None:
        by_player: dict[int, list[tuple[int, float]]] = defaultdict(list)
        for p, t, v in sorted(rows, key=lambda r: r[1]):
            by_player[p].append((t, v))
        self.turns = {p: [t for t, _ in rs] for p, rs in by_player.items()}
        self.values = {p: [v for _, v in rs] for p, rs in by_player.items()}

    def at(self, player: int, turn: int) -> float | None:
        turns = self.turns.get(player)
        if not turns:
            return None
        if turn > turns[-1] + 1:
            return None  # the record stopped: the player was eliminated, so there is no current value
        i = bisect_right(turns, turn) - 1
        return self.values[player][i] if i >= 0 else None


def era_bounds(log: EventLog) -> list[tuple[str, int, int]]:
    last_turn = log.game.turn - 1
    starts = [(e.details.get("era", "?"), e.turn) for e in log.events if e.type == "ERA_STARTED"]
    bounds = [("Ancient Era", 1)] + starts
    return [
        (era, start, (bounds[i + 1][1] - 1) if i + 1 < len(bounds) else last_turn)
        for i, (era, start) in enumerate(bounds)
        if start <= last_turn
    ]


class FactBook:
    def __init__(self) -> None:
        self.facts: list[Fact] = []

    def add(self, turn: int, text: str, values: dict, sources: list[str]) -> str:
        fact = Fact(id=f"F{len(self.facts) + 1:04d}", turn=turn, text=text, values=values, sources=sources)
        self.facts.append(fact)
        return fact.id


def city_counts(events: list[Event]) -> list[tuple[int, Counter]]:
    """(turn, cities per player after that turn's events), in turn order."""
    owned: Counter = Counter()
    out: list[tuple[int, Counter]] = []
    for e in events:
        if e.type == "CITY_FOUNDED":
            owned[e.actors[0]] += 1
        elif e.type in ("CITY_CAPTURED", "CITY_TRANSFERRED"):
            owned[e.actors[0]] += 1
            owned[e.actors[1]] -= 1
        elif e.type == "CITY_RAZED":
            owned[e.actors[-1]] -= 1
        else:
            continue
        out.append((e.turn, Counter(owned)))
    return out


def build_chapters(
    log: EventLog, importance: dict[str, int], storylines: list[Storyline], protagonist: int | None
) -> tuple[list[Chapter], list[Fact]]:
    name = Namer(log)
    book = FactBook()
    majors = [p.slot for p in log.players if p.kind == "major"]
    series = {s.dataset: (s, Series(s.rows)) for s in log.stats}
    counts = city_counts(log.events)
    by_id = {e.id: e for e in log.events}

    chapters = []
    for n, (era, start, end) in enumerate(era_bounds(log), start=1):
        events = [e for e in log.events if start <= e.turn <= end]
        facts: list[str] = []

        # Standings at the end of the era.
        for dataset, label in STANDINGS:
            if dataset not in series:
                continue
            values = {p: series[dataset][1].at(p, end) for p in majors}
            ranked = sorted(((p, v) for p, v in values.items() if v), key=lambda kv: -kv[1])
            if ranked:
                text = (
                    f"{label.capitalize()} at the end of the {era} (turn {end}): "
                    + ", ".join(f"{name(p)} {v:,.0f}" for p, v in ranked)
                    + "."
                )
                facts.append(
                    book.add(end, text, {name(p): round(v, 1) for p, v in ranked}, [f"stats:{dataset}@T{end}"])
                )

        # Changes of score leader during the era.
        if "REPLAYDATASET_SCOREPERTURN" in series:
            score = series["REPLAYDATASET_SCOREPERTURN"][1]
            leaders = []
            for t in range(start, end + 1):
                vals = [(score.at(p, t) or 0, -p, p) for p in majors]
                best = max(vals)
                leaders.append((t, best[2] if best[0] > 0 else None))
            current = None
            for i, (t, leader) in enumerate(leaders):
                if leader is None or leader == current:
                    continue
                window = leaders[i : i + LEAD_MIN_TURNS]
                if all(lead == leader for _, lead in window) and (len(window) == LEAD_MIN_TURNS or t == start):
                    if current is not None:
                        facts.append(
                            book.add(
                                t,
                                f"{name(leader)} overtook {name(current)} as the score leader on turn {t}.",
                                {"leader": leader, "previous": current},
                                [f"stats:REPLAYDATASET_SCOREPERTURN@T{t}"],
                            )
                        )
                    current = leader

        # Cities held at the end of the era.
        held = next((c for t, c in reversed(counts) if t <= end), None)
        if held:
            ranked_cities = sorted(((p, c) for p, c in held.items() if c > 0 and p in majors), key=lambda kv: -kv[1])
            text = f"Cities held at the end of the {era}: " + ", ".join(f"{name(p)} {c}" for p, c in ranked_cities)
            facts.append(
                book.add(
                    end,
                    text + ".",
                    {name(p): c for p, c in ranked_cities},
                    ["events:CITY_FOUNDED,CITY_CAPTURED,CITY_RAZED,CITY_TRANSFERRED"],
                )
            )

        # Tallies of minor events.
        for label, match in TALLIES:
            hits = [e for e in events if match(e) and e.actors]
            if not hits:
                continue
            tally = Counter(e.actors[0] for e in hits)
            text = f"In the {era}, {label}: " + ", ".join(f"{name(p)} {c}" for p, c in tally.most_common()) + "."
            facts.append(book.add(end, text, {name(p): c for p, c in tally.most_common()}, [e.id for e in hits]))

        # Key events: everything important, topped up with the next most important.
        ranked_events = sorted(events, key=lambda e: (-importance.get(e.id, 0), e.turn, e.id))
        must = [e for e in ranked_events if importance.get(e.id, 0) >= KEY_EVENT_MIN][:KEY_EVENT_MAX]
        extra = [e for e in ranked_events if e not in must][: max(0, KEY_EVENT_BUDGET - len(must))]
        key = sorted(must + [e for e in extra if importance.get(e.id, 0) > 10], key=lambda e: (e.turn, e.id))

        # Storylines with something happening this era.
        def active(s: Storyline, start: int = start, end: int = end) -> bool:
            here = [by_id[i] for i in s.events if start <= by_id[i].turn <= end]
            if s.kind == "civilization":
                return any(importance.get(e.id, 0) >= 40 for e in here)
            return bool(here)

        lines = sorted((s for s in storylines if active(s)), key=lambda s: (-s.importance, s.turn_start))
        lines = [s for s in lines if s.kind != "civilization" or s.actors == [protagonist]][:CHAPTER_STORYLINES] + [
            s for s in lines if s.kind == "civilization" and s.actors != [protagonist]
        ]

        chapters.append(
            Chapter(
                number=n,
                title=f"The {era}",
                era=era,
                turn_start=start,
                turn_end=end,
                key_events=[e.id for e in key],
                storylines=[s.id for s in lines],
                facts=facts,
                event_count=len(events),
            )
        )
    return chapters, book.facts
