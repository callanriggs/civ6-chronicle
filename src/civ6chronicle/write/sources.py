"""Keep a written book's citations correct when the event log is rebuilt.

Event IDs (E0001...) are numbered in turn order, so a newly detected event
shifts every later ID. A book therefore records the stable key of every ID it
cites when it is written. Before rendering, `refresh` maps the cites to the
current IDs through those keys and validates every claim again against the
current data: a claim whose sources are gone, or that the data no longer
supports, is dropped with a warning rather than printed.
"""

from __future__ import annotations

from ..events.model import EventLog
from ..story.model import Fact, Story
from .model import Book, Claim
from .validate import Validator


def fact_key(fact: Fact) -> str:
    """Facts have no detection key; their label (the text before any colon) and turn identify them."""
    return f"fact:{fact.turn}:{fact.text.split(':')[0]}"


def source_keys(log: EventLog, story: Story) -> dict[str, str]:
    keys = {e.id: e.key for e in log.events}
    keys.update({f.id: fact_key(f) for f in story.facts})
    return keys


def record_sources(book: Book, log: EventLog, story: Story) -> None:
    keys = source_keys(log, story)
    book.sources = {
        cid: keys[cid] for ch in book.chapters for p in ch.paragraphs for c in p for cid in c.cites if cid in keys
    }


def refresh(book: Book, log: EventLog, story: Story) -> tuple[Book, list[str]]:
    """A copy of the book with cites mapped to the current IDs and unsupported claims removed."""
    book = book.model_copy(deep=True)
    warnings: list[str] = []
    current = {key: cid for cid, key in source_keys(log, story).items()}
    if not book.sources:
        warnings.append(
            "This book does not record its sources' keys (written by an older version): citations "
            "are used as they are, which is only right if the event log has not changed since."
        )
    validator = Validator(log, story)
    chapters = {ch.number: ch for ch in story.chapters}
    # Which items a chapter's prompt offered is a rule for writing; here any current item may support a claim.
    every_id = set(current.values())

    for ch in book.chapters:
        plan = chapters.get(ch.number)
        paragraphs = []
        for para in ch.paragraphs:
            kept = []
            for claim in para:
                cites = [current.get(book.sources[c]) if book.sources else c for c in claim.cites]
                if None in cites:
                    warnings.append(f'Chapter {ch.number}: dropped "{claim.text}": a source no longer exists.')
                    continue
                claim = Claim(text=claim.text, cites=cites)
                reasons = validator.check(claim, every_id) if plan else ["its chapter is no longer in the story"]
                if reasons:
                    warnings.append(f'Chapter {ch.number}: dropped "{claim.text}": {"; ".join(reasons)}.')
                    continue
                kept.append(claim)
            if kept:
                paragraphs.append(kept)
        ch.paragraphs = paragraphs
    record_sources(book, log, story)
    return book, warnings
