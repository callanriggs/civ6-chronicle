"""Check every claim against the material it cites. Pure code: no API calls.

A claim is rejected when:
* it cites nothing;
* it cites an ID that does not exist, or that was not given for this chapter;
* it names a civilization, leader or city that none of its cited items mention;
* it mentions a turn that none of its cited items happened on;
* it claims a world first ("the first in the world", "the first to ...") but none of
  its cited items is one. The game words a civilization's own firsts ("First Discovery
  of a Natural Wonder") almost like world firsts ("World's First Civic of New Era").

Rejected claims are removed from the chapter and kept in a list for review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..events.model import EventLog
from ..story.model import Story
from .model import ChapterDraft, Claim, RejectedClaim

WORLD_FIRST_CLAIM = re.compile(
    r"\b(?:world['’]?s first|first in the world|the first (?:\w+ ){0,3}to|first (?:anywhere|of all|ever))\b"
    r"|\bbefore any(?:one| other| rival)\b",
    re.IGNORECASE,
)
WORLD_FIRST_SOURCE = re.compile(r"world['’]?s first|first in the world|before any", re.IGNORECASE)
TURN_RE = re.compile(r"\bturns?\s+(\d+)(?:\s*(?:-|–|to|and)\s*(\d+))?", re.IGNORECASE)


@dataclass
class Source:
    text: str  # everything the item says, for name checks
    turns: tuple[int, int]  # earliest and latest possible turn


class Validator:
    def __init__(self, log: EventLog, story: Story) -> None:
        self.sources: dict[str, Source] = {}
        players = {p.slot: p for p in log.players}
        for e in log.events:
            names = [players[a].civilization_name or "" for a in e.actors if a in players]
            if e.type == "SUZERAIN_CHANGED":
                names += [
                    players[s].civilization_name or ""
                    for s in (e.details.get("new"), e.details.get("old"), e.details.get("city_state"))
                    if s in players
                ]
            text = " ".join([e.summary, e.city or "", *names])
            self.sources[e.id] = Source(text, e.turn_range or (e.turn, e.turn))
        for f in story.facts:
            self.sources[f.id] = Source(f.text + " " + " ".join(map(str, f.values)), (f.turn, f.turn))

        # Every proper name the checks look for, mapped to the name a source must contain.
        self.names: dict[str, str] = {}
        for p in log.players:
            if p.kind in ("major", "city_state") and p.civilization_name:
                self.names[p.civilization_name] = p.civilization_name
                if p.leader_name and p.kind == "major":
                    self.names[p.leader_name] = p.civilization_name
        for e in log.events:
            if e.city:
                self.names.setdefault(e.city, e.city)
        # Longest first, so "Mexico City" is matched before "Mexico".
        self.patterns = sorted(
            ((re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])"), n, need) for n, need in self.names.items()),
            key=lambda x: -len(x[1]),
        )

    def check(self, claim: Claim, allowed: set[str]) -> list[str]:
        reasons = []
        cites = [c.strip() for c in claim.cites]
        if not cites:
            return ["no citations"]
        for cid in cites:
            if cid not in self.sources:
                reasons.append(f"unknown citation {cid}")
            elif cid not in allowed:
                reasons.append(f"{cid} was not given for this chapter")
        known = [self.sources[c] for c in cites if c in self.sources]
        if not known:
            return reasons
        cited_text = " ".join(s.text for s in known)

        text = claim.text
        for pattern, name, need in self.patterns:
            if pattern.search(text):
                text = pattern.sub(" ", text)  # don't match "Mexico" again inside "Mexico City"
                if need not in cited_text:
                    reasons.append(f"names {name} but no cited item involves {need}")

        if WORLD_FIRST_CLAIM.search(claim.text) and not WORLD_FIRST_SOURCE.search(cited_text):
            reasons.append("claims a world first, but no cited item is one")

        for m in TURN_RE.finditer(claim.text):
            for raw in m.groups():
                if raw is None:
                    continue
                turn = int(raw)
                if not any(lo <= turn <= hi for lo, hi in (s.turns for s in known)):
                    reasons.append(f"mentions turn {turn}, which no cited item happened on")
        return reasons

    def apply(self, draft: ChapterDraft, allowed: set[str]) -> tuple[list[list[Claim]], list[RejectedClaim]]:
        kept: list[list[Claim]] = []
        rejected: list[RejectedClaim] = []
        for i, paragraph in enumerate(draft.paragraphs):
            good: list[Claim] = []
            mine: list[RejectedClaim] = []
            for claim in paragraph.claims:
                reasons = self.check(claim, allowed)
                if reasons:
                    mine.append(
                        RejectedClaim(
                            paragraph=i, text=claim.text, cites=claim.cites, reasons=reasons, position=len(good)
                        )
                    )
                else:
                    good.append(claim)
            for r in mine:
                r.kept_paragraph = len(kept) if good else None
            rejected.extend(mine)
            if good:
                kept.append(good)
        return kept, rejected
