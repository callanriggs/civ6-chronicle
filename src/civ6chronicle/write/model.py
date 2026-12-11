"""What Claude writes, and what the book keeps after validation."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Claim(BaseModel):
    text: str = Field(description="One or two sentences of the chapter.")
    cites: list[str] = Field(description="Event IDs (E0001) and fact IDs (F0001) that support this text.")


class Paragraph(BaseModel):
    claims: list[Claim]


class ChapterDraft(BaseModel):
    """Claude's structured answer for one chapter."""

    title: str
    paragraphs: list[Paragraph]
    summary_for_next_chapter: str = Field(description="A few sentences carrying the story forward. Not printed.")


class RejectedClaim(BaseModel):
    paragraph: int = Field(description="Index of the paragraph in the model's draft.")
    text: str
    cites: list[str]
    reasons: list[str]
    kept_paragraph: int | None = Field(
        None, description="Index of its paragraph in the chapter as kept; None if none of that paragraph was kept."
    )
    position: int | None = Field(None, description="How many kept claims of its paragraph came before it.")


class Usage(BaseModel):
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = Field(False, description="Loaded from the local cache: no API call, no cost.")


class WrittenChapter(BaseModel):
    number: int
    era: str
    turn_start: int
    turn_end: int
    title: str
    paragraphs: list[list[Claim]] = Field(default_factory=list, description="Only claims that passed validation.")
    rejected: list[RejectedClaim] = Field(default_factory=list)
    summary_for_next_chapter: str = ""
    usage: Usage
    needs_review: bool = False


class Book(BaseModel):
    title: str
    chapters: list[WrittenChapter] = Field(default_factory=list)
    total_cost_usd: float = 0.0
    sources: dict[str, str] = Field(
        default_factory=dict,
        description="Stable key of every event or fact ID cited, so citations survive a rebuilt event log.",
    )
