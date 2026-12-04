"""Phase 4: write one chapter per era with Claude, citing events and facts, and validate every claim."""

from .model import Book, Claim, WrittenChapter
from .validate import Validator
from .writer import Settings, WriteError, Writer

__all__ = ["Book", "Claim", "Settings", "Validator", "WriteError", "WrittenChapter", "Writer"]
