"""Write the chapters with Claude, one era at a time, then validate every claim.

Costs are kept down by design:
* each chapter is one request; validation is plain code, never another request;
* responses are cached on disk by a hash of the exact request, so re-running
  costs nothing unless the material or settings changed;
* ``estimate`` counts tokens with the free token-counting endpoint, and a
  spending cap stops the run before a request that could exceed it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..events.model import EventLog
from ..story.model import Story
from .model import Book, ChapterDraft, Usage, WrittenChapter
from .prompt import OUTPUT_SCHEMA, SYSTEM, ChapterPrompt, build_prompt
from .sources import record_sources
from .validate import Validator

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
MAX_TOKENS = 16000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# US$ per million tokens (input, output). Thinking tokens are billed as output.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-4-8": (5.00, 25.00),
    "claude-sonnet-5": (2.00, 10.00),
}
REVIEW_THRESHOLD = 0.2  # flag a chapter when more than this share of its claims was rejected
PLACEHOLDER_SUMMARY = "x " * 120  # stands in for an unwritten summary when estimating


class WriteError(RuntimeError):
    pass


def cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES.get(model, PRICES[DEFAULT_MODEL])
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def load_env(path: Path = Path(".env")) -> None:
    """Read KEY=value lines from .env into the environment (without overriding what is set)."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            if value:
                os.environ.setdefault(key.strip(), value)


@dataclass
class Settings:
    model: str = DEFAULT_MODEL
    effort: str = DEFAULT_EFFORT
    cache_dir: Path = Path("output/.cache")
    max_cost: float = 1.00


def request_body(prompt: ChapterPrompt, settings: Settings) -> dict:
    return {
        "model": settings.model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": prompt.user}],
        "output_config": {"effort": settings.effort, "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
    }


def cache_key(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:24]


class Writer:
    def __init__(self, log: EventLog, story: Story, settings: Settings, client=None) -> None:  # noqa: ANN001
        self.log, self.story, self.settings = log, story, settings
        self.validator = Validator(log, story)
        self._client = client

    @property
    def client(self):  # noqa: ANN201
        if self._client is None:
            import anthropic

            load_env()
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise WriteError("ANTHROPIC_API_KEY is not set (add it to .env)")
            self._client = anthropic.Anthropic()
        return self._client

    # -- estimate (free) -----------------------------------------------------------------

    def estimate(self) -> list[dict]:
        rows = []
        summary = None
        for chapter in self.story.chapters:
            prompt = build_prompt(self.log, self.story, chapter, summary)
            body = request_body(prompt, self.settings)
            path = self.settings.cache_dir / f"{cache_key(body)}.json"
            cached = path.is_file()
            counted = self.client.messages.count_tokens(
                model=body["model"],
                system=body["system"],
                messages=body["messages"],
                output_config=body["output_config"],
            )
            words_out = round(prompt.target_words * 1.8)  # JSON, citations and the summary add ~80%
            low, high = words_out, words_out * 3  # thinking at medium effort adds up to ~2x more
            rows.append(
                {
                    "chapter": chapter.number,
                    "era": chapter.era,
                    "input_tokens": counted.input_tokens,
                    "output_tokens": (low, high),
                    "cached": cached,
                    "cost": (0.0, 0.0)
                    if cached
                    else (
                        cost(self.settings.model, counted.input_tokens, low),
                        cost(self.settings.model, counted.input_tokens, high),
                    ),
                }
            )
            # The next chapter's prompt includes this chapter's summary: use the real one if it is cached.
            summary = PLACEHOLDER_SUMMARY
            if cached:
                text = json.loads(path.read_text(encoding="utf-8"))["text"]
                summary = ChapterDraft.model_validate_json(text).summary_for_next_chapter
        return rows

    # -- write -----------------------------------------------------------------------------

    def _call(self, body: dict) -> tuple[str, Usage]:
        import anthropic

        path = self.settings.cache_dir / f"{cache_key(body)}.json"
        if path.is_file():
            saved = json.loads(path.read_text(encoding="utf-8"))
            usage = Usage.model_validate(saved["usage"])
            return saved["text"], usage.model_copy(update={"cost_usd": 0.0, "cached": True})
        try:
            response = self.client.beta.messages.create(
                **body,
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as exc:
            raise WriteError("the API key was rejected - check ANTHROPIC_API_KEY in .env") from exc
        except anthropic.RateLimitError as exc:
            raise WriteError("rate limited - wait a minute and run again (finished chapters are kept)") from exc
        except anthropic.APIStatusError as exc:
            raise WriteError(f"API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise WriteError("could not reach the API - check the internet connection") from exc

        if response.stop_reason == "refusal":
            raise WriteError("the model declined to write this chapter")
        if response.stop_reason == "max_tokens":
            raise WriteError("the response was cut off (max_tokens); nothing was saved")
        text = next((b.text for b in response.content if b.type == "text"), "")
        usage = Usage(
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cost_usd=cost(response.model, response.usage.input_tokens, response.usage.output_tokens),
        )
        self.settings.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"text": text, "usage": usage.model_dump(), "request_id": response._request_id}),
            encoding="utf-8",
        )
        return text, usage

    def write(
        self, progress: Callable[[WrittenChapter], None] | None = None, estimates: list[dict] | None = None
    ) -> Book:
        protagonist = next((p for p in self.story.players if p.slot == self.story.protagonist), None)
        title = f"The Chronicle of {protagonist.civilization_name}" if protagonist else "A Chronicle"
        book = Book(title=title)
        summary = None
        for i, chapter in enumerate(self.story.chapters):
            prompt = build_prompt(self.log, self.story, chapter, summary)
            body = request_body(prompt, self.settings)
            if estimates and not (self.settings.cache_dir / f"{cache_key(body)}.json").is_file():
                worst = estimates[i]["cost"][1] if i < len(estimates) else 0.0
                if book.total_cost_usd + worst > self.settings.max_cost:
                    raise WriteError(
                        f"stopping before chapter {chapter.number}: it could take spending past the "
                        f"${self.settings.max_cost:.2f} cap (spent ${book.total_cost_usd:.3f} so far). "
                        "Raise --max-cost to continue; written chapters are kept."
                    )
            text, usage = self._call(body)
            try:
                draft = ChapterDraft.model_validate_json(text)
            except ValueError as exc:
                raise WriteError(f"chapter {chapter.number}: the response was not valid chapter JSON") from exc
            kept, rejected = self.validator.apply(draft, prompt.allowed)
            total = sum(len(p.claims) for p in draft.paragraphs) or 1
            written = WrittenChapter(
                number=chapter.number,
                era=chapter.era,
                turn_start=chapter.turn_start,
                turn_end=chapter.turn_end,
                title=draft.title,
                paragraphs=kept,
                rejected=rejected,
                summary_for_next_chapter=draft.summary_for_next_chapter,
                usage=usage,
                needs_review=len(rejected) / total > REVIEW_THRESHOLD,
            )
            book.chapters.append(written)
            book.total_cost_usd += usage.cost_usd
            summary = draft.summary_for_next_chapter
            if progress:
                progress(written)
        record_sources(book, self.log, self.story)
        return book
