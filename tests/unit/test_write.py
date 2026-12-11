"""Chapter writing with a fake API client: prompts, validation, caching and the spending cap.

No test here calls the real API.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from civ6chronicle.events.model import Event, EventLog
from civ6chronicle.model import GameInfo, Player
from civ6chronicle.story.model import Chapter, Fact, Story, Storyline
from civ6chronicle.write import Claim, Settings, Validator, WriteError, Writer
from civ6chronicle.write.prompt import build_prompt
from civ6chronicle.write.writer import cost

PLAYERS = [
    Player(slot=0, kind="major", civilization_name="Spain", leader_name="Philip II"),
    Player(slot=1, kind="major", civilization_name="India", leader_name="Gandhi"),
    Player(slot=2, kind="city_state", civilization_name="Brussels"),
]


def log_fixture() -> EventLog:
    def ev(n, turn, type_, actors, summary, **kw):
        return Event(
            id=f"E{n:04d}", key=str(n), turn=turn, type=type_, actors=actors, summary=summary, sources=["test"], **kw
        )

    return EventLog(
        game=GameInfo(turn=60, game_speed="GAMESPEED_QUICK"),
        players=PLAYERS,
        events=[
            ev(1, 1, "CITY_FOUNDED", [0], "Spain founded Madrid.", city="Madrid"),
            ev(2, 1, "CITY_FOUNDED", [1], "India founded Delhi.", city="Delhi"),
            ev(3, 20, "WONDER_BUILT", [1], "India completed a wonder in Delhi.", city="Delhi"),
            ev(
                4,
                30,
                "SUZERAIN_CHANGED",
                [0, 2],
                "Spain became suzerain of Brussels.",
                details={"city_state": 2, "new": 0, "old": None},
            ),
            ev(5, 41, "ERA_STARTED", [0, 1], "The Classical Era began."),
            ev(6, 45, "CITY_FOUNDED", [0], "Spain founded Toledo.", city="Toledo"),
        ],
    )


def story_fixture() -> Story:
    return Story(
        game=GameInfo(turn=60),
        players=PLAYERS,
        protagonist=0,
        importance={f"E{n:04d}": 50 for n in range(1, 7)},
        storylines=[
            Storyline(
                id="S001",
                kind="civilization",
                title="Spain under Philip II",
                actors=[0],
                turn_start=1,
                turn_end=59,
                importance=60,
                events=["E0001", "E0004", "E0006"],
            )
        ],
        facts=[
            Fact(
                id="F0001",
                turn=40,
                text="Score at the end of the Ancient Era (turn 40): India 95, Spain 59.",
                values={"India": 95, "Spain": 59},
            )
        ],
        chapters=[
            Chapter(
                number=1,
                title="The Ancient Era",
                era="Ancient Era",
                turn_start=1,
                turn_end=40,
                key_events=["E0001", "E0002", "E0003"],
                storylines=["S001"],
                facts=["F0001"],
            ),
            Chapter(
                number=2,
                title="The Classical Era",
                era="Classical Era",
                turn_start=41,
                turn_end=59,
                key_events=["E0005", "E0006"],
                storylines=["S001"],
                facts=[],
            ),
        ],
    )


def check(text: str, cites: list[str], allowed: set[str] | None = None) -> list[str]:
    v = Validator(log_fixture(), story_fixture())
    return v.check(Claim(text=text, cites=cites), allowed or set(v.sources))


# -- prompts ------------------------------------------------------------------------------


def test_prompt_contains_only_chapter_material() -> None:
    prompt = build_prompt(log_fixture(), story_fixture(), story_fixture().chapters[0], None)
    # Key events, plus the chapter's storyline events (E0004), plus its facts.
    assert prompt.allowed == {"E0001", "E0002", "E0003", "E0004", "F0001"}
    assert "E0006" not in prompt.user  # a later chapter's event
    assert '"protagonist": true' in prompt.user


# -- validation ------------------------------------------------------------------------------


def test_good_claim_passes() -> None:
    assert check("Philip II's Spain raised Madrid by the sea.", ["E0001"]) == []
    assert check("Gandhi's India finished a great wonder in Delhi on turn 20.", ["E0003"]) == []
    assert check("Spain won over the city-state of Brussels.", ["E0004"]) == []
    assert check("India led Spain in score.", ["F0001"]) == []


def test_claims_without_valid_citations_are_rejected() -> None:
    assert check("Spain founded Madrid.", []) == ["no citations"]
    assert check("Spain founded Madrid.", ["E9999"]) == ["unknown citation E9999"]
    assert check("Spain founded Madrid.", ["E0001"], allowed={"E0002"}) == ["E0001 was not given for this chapter"]


def test_names_must_be_supported_by_citations() -> None:
    reasons = check("India founded Madrid alongside Spain.", ["E0001"])
    assert reasons == ["names India but no cited item involves India"]
    assert check("Spain founded Toledo.", ["E0001"]) == ["names Toledo but no cited item involves Toledo"]
    # A leader's name needs their civilization in the cited items.
    assert check("Gandhi watched Madrid rise.", ["E0001"]) == ["names Gandhi but no cited item involves India"]


def test_turn_numbers_must_match_citations() -> None:
    assert check("On turn 1 Spain founded Madrid.", ["E0001"]) == []
    assert check("On turn 5 Spain founded Madrid.", ["E0001"]) == ["mentions turn 5, which no cited item happened on"]


# -- writing with a fake client ------------------------------------------------------------------


class FakeClient:
    def __init__(self, drafts: list[dict], stop_reason: str = "end_turn") -> None:
        self.drafts, self.stop_reason, self.calls = list(drafts), stop_reason, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **body):
        self.calls.append(body)
        draft = self.drafts.pop(0)
        resp = SimpleNamespace(
            stop_reason=self.stop_reason,
            model=body["model"],
            _request_id="req_test",
            content=[SimpleNamespace(type="text", text=json.dumps(draft))],
            usage=SimpleNamespace(input_tokens=10_000, output_tokens=2_000),
        )
        return resp


DRAFTS = [
    {
        "title": "Founders",
        "summary_for_next_chapter": "Spain and India grew.",
        "paragraphs": [
            {
                "claims": [
                    {"text": "Spain founded Madrid.", "cites": ["E0001"]},
                    {"text": "India raised a wonder in Delhi.", "cites": ["E0003"]},
                    {"text": "India invented the wheel.", "cites": []},
                ]
            }
        ],
    },
    {
        "title": "A New Age",
        "summary_for_next_chapter": "",
        "paragraphs": [
            {
                "claims": [
                    {"text": "A new era dawned.", "cites": ["E0005"]},
                    {"text": "Spain founded Toledo.", "cites": ["E0006"]},
                ]
            }
        ],
    },
]


def test_write_validates_and_chains_summaries(tmp_path: Path) -> None:
    client = FakeClient(DRAFTS)
    writer = Writer(log_fixture(), story_fixture(), Settings(cache_dir=tmp_path), client=client)
    book = writer.write()
    first, second = book.chapters
    assert [c.text for c in first.paragraphs[0]] == ["Spain founded Madrid.", "India raised a wonder in Delhi."]
    assert first.rejected[0].reasons == ["no citations"] and first.needs_review
    assert not second.rejected
    assert "Spain and India grew." in client.calls[1]["messages"][0]["content"]  # running summary
    assert client.calls[0]["output_config"]["effort"] == "medium"
    assert book.total_cost_usd == pytest.approx(2 * cost("claude-opus-5-5", 10_000, 2_000))
    assert book.title == "The Chronicle of Spain"


def test_second_run_uses_cache_and_costs_nothing(tmp_path: Path) -> None:
    Writer(log_fixture(), story_fixture(), Settings(cache_dir=tmp_path), client=FakeClient(DRAFTS)).write()
    again = FakeClient([])
    book = Writer(log_fixture(), story_fixture(), Settings(cache_dir=tmp_path), client=again).write()
    assert again.calls == [] and book.total_cost_usd == 0
    assert all(ch.usage.cached for ch in book.chapters)


def test_spending_cap_stops_before_a_request(tmp_path: Path) -> None:
    client = FakeClient(DRAFTS)
    writer = Writer(log_fixture(), story_fixture(), Settings(cache_dir=tmp_path, max_cost=0.10), client=client)
    estimates = [{"cost": (0.05, 0.08)}, {"cost": (0.05, 0.08)}]
    with pytest.raises(WriteError, match="cap"):
        writer.write(estimates=estimates)
    assert len(client.calls) == 1  # chapter 1 written, chapter 2 never sent


def test_refusal_is_an_error_and_not_cached(tmp_path: Path) -> None:
    writer = Writer(
        log_fixture(), story_fixture(), Settings(cache_dir=tmp_path), client=FakeClient(DRAFTS, stop_reason="refusal")
    )
    with pytest.raises(WriteError, match="declined"):
        writer.write()
    assert list(tmp_path.iterdir()) == []


def test_world_first_claims_need_a_world_first_source() -> None:
    log, story = log_fixture(), story_fixture()
    log.events.append(
        Event(
            id="E0007",
            key="7",
            turn=2,
            type="MOMENT",
            actors=[0],
            sources=["test"],
            summary="Spain: First Discovery of a New Continent.",
        )
    )
    log.events.append(
        Event(
            id="E0008",
            key="8",
            turn=3,
            type="MOMENT",
            actors=[1],
            sources=["test"],
            summary="India: World's First Civic of New Era.",
        )
    )
    v = Validator(log, story)
    allowed = set(v.sources)
    reason = ["claims a world first, but no cited item is one"]
    assert v.check(Claim(text="Spain was the first to discover a new continent.", cites=["E0007"]), allowed) == reason
    assert v.check(Claim(text="Spain's explorers found a new continent.", cites=["E0007"]), allowed) == []
    assert (
        v.check(Claim(text="India was the first in the world to adopt the new civic.", cites=["E0008"]), allowed) == []
    )


def test_estimate_recognises_cached_chapters(tmp_path: Path) -> None:
    client = FakeClient(DRAFTS)
    client.messages = SimpleNamespace(count_tokens=lambda **body: SimpleNamespace(input_tokens=1000))
    writer = Writer(log_fixture(), story_fixture(), Settings(cache_dir=tmp_path), client=client)
    assert [row["cached"] for row in writer.estimate()] == [False, False]
    writer.write()
    assert [row["cached"] for row in writer.estimate()] == [True, True]  # chapter 2 uses chapter 1's real summary


def test_rejected_claims_record_where_they_were_written() -> None:
    from civ6chronicle.write.model import ChapterDraft
    from civ6chronicle.write.model import Paragraph as DraftParagraph

    log, story = log_fixture(), story_fixture()
    draft = ChapterDraft(
        title="T",
        paragraphs=[
            DraftParagraph(claims=[Claim(text="Nothing cited.", cites=[])]),
            DraftParagraph(
                claims=[
                    Claim(text="Also nothing.", cites=[]),
                    *[Claim(text=e.summary, cites=[e.id]) for e in log.events[:1]],
                    Claim(text="Nothing again.", cites=[]),
                ]
            ),
        ],
        summary_for_next_chapter="",
    )
    kept, rejected = Validator(log, story).apply(draft, {e.id for e in log.events})
    assert len(kept) == 1
    assert [(r.paragraph, r.kept_paragraph, r.position) for r in rejected] == [(0, None, 0), (1, 0, 0), (1, 0, 1)]
