"""A plain Markdown version of the written book, with citations, for reading and review."""

from __future__ import annotations

from ..events.model import EventLog
from ..story.model import Story
from .model import Book


def to_markdown(book: Book, log: EventLog, story: Story) -> str:
    events = {e.id: e for e in log.events}
    facts = {f.id: f for f in story.facts}
    out = [f"# {book.title}", ""]
    for ch in book.chapters:
        out += [f"## Chapter {ch.number}: {ch.title}", f"*{ch.era}, turns {ch.turn_start}-{ch.turn_end}*", ""]
        for paragraph in ch.paragraphs:
            out += [" ".join(f"{c.text} [{', '.join(c.cites)}]" for c in paragraph), ""]
        if ch.rejected:
            out += ["<details><summary>Rejected claims</summary>", ""]
            out += [f"- {r.text} [{', '.join(r.cites)}]: {'; '.join(r.reasons)}" for r in ch.rejected]
            out += ["", "</details>", ""]
    cited = sorted({c for ch in book.chapters for p in ch.paragraphs for claim in p for c in claim.cites})
    out += ["## Sources", ""]
    for cid in cited:
        if cid in events:
            e = events[cid]
            out.append(f"- **{cid}** (turn {e.turn}): {e.summary}  \n  _from {', '.join(e.sources)}_")
        elif cid in facts:
            out.append(f"- **{cid}**: {facts[cid].text}")
    return "\n".join(out) + "\n"
