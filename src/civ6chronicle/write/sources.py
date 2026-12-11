"""Keep a written book's citations correct when the event log is rebuilt.

Event IDs (E0001...) are numbered in turn order, so a newly detected event
shifts every later ID. A book therefore records the stable key of every ID it
cites when it is written. Before rendering, `refresh` maps the cites to the
current IDs through those keys and validates every claim again against the
current data: a claim whose sources are gone, or that the data no longer
supports, is dropped with a warning rather than printed. Rejected claims are
checked again too: one that now passes (say, because a source's wording was
fixed) goes back where it was written.
"""

from __future__ import annotations

from ..events.model import EventLog
from ..story.model import Fact, Story
from .model import Book, Claim, RejectedClaim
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
    cited = [cid for ch in book.chapters for p in ch.paragraphs for c in p for cid in c.cites]
    cited += [cid for ch in book.chapters for r in ch.rejected for cid in r.cites]
    book.sources = {cid: keys[cid] for cid in cited if cid in keys}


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

    def mapped(cites: list[str]) -> list[str | None]:
        if not book.sources:
            return list(cites)
        return [current.get(book.sources[c]) if c in book.sources else None for c in cites]

    for ch in book.chapters:
        plan = chapters.get(ch.number)
        restore_rejected(ch, mapped, validator, every_id, warnings, written_before_positions=not ch.rejected
                         or all(r.position is None for r in ch.rejected))  # fmt: skip
        paragraphs = []
        for para in ch.paragraphs:
            kept = []
            for claim in para:
                cites = mapped(claim.cites)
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


def restore_rejected(ch, mapped, validator, every_id, warnings, written_before_positions):  # noqa: ANN001
    """Put back rejected claims that the current data supports, where they were written."""
    still: list[RejectedClaim] = []
    inserts: list[tuple[int, int, Claim]] = []
    for r in ch.rejected:
        cites = mapped(r.cites)
        if None in cites:
            still.append(r)
            continue
        claim = Claim(text=r.text, cites=[c for c in cites if c is not None])
        reasons = validator.check(claim, every_id)
        if reasons:
            still.append(r.model_copy(update={"cites": claim.cites, "reasons": reasons}))
            continue
        # Books written before positions were recorded: the draft paragraph number is right
        # unless an earlier paragraph was dropped whole, and the claim goes at its end.
        para = r.kept_paragraph if not written_before_positions else r.paragraph
        if para is None or para >= len(ch.paragraphs):
            still.append(r)  # its paragraph is gone; leave it out rather than misplace it
            continue
        position = r.position if r.position is not None else len(ch.paragraphs[para])
        inserts.append((para, position, claim))
        warnings.append(f'Chapter {ch.number}: restored "{r.text}": its sources now support it.')
    # Insert from the back so earlier positions stay valid; claims at the same spot keep their order.
    order = sorted(range(len(inserts)), key=lambda i: (inserts[i][0], inserts[i][1], i), reverse=True)
    for para, position, claim in (inserts[i] for i in order):
        ch.paragraphs[para].insert(min(position, len(ch.paragraphs[para])), claim)
    ch.rejected = still
