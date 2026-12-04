"""Command-line interface: ``chronicle parse``, ``chronicle detect`` and ``chronicle story``."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated

import typer

from .parse import parse_save

app = typer.Typer(help="Turn a Civilization VI game into an illustrated history book.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """Civ VI Chronicle."""
    # Windows consoles default to a legacy code page; names like "Rā-Kedet" need UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


@app.command()
def parse(
    saves: Annotated[list[Path], typer.Argument(help="One or more .Civ6Save files, or folders of them.")],
    out: Annotated[Path | None, typer.Option("--out", "-o", help="Output file (one save) or folder (several).")] = None,
    tiles: Annotated[bool, typer.Option(help="Include every map tile (large).")] = True,
    indent: Annotated[int | None, typer.Option(help="JSON indent; omit for compact output.")] = None,
) -> None:
    """Read save files and write what we can extract as JSON."""
    files: list[Path] = []
    for path in saves:
        files.extend(sorted(path.glob("*.Civ6Save")) if path.is_dir() else [path])
    if not files:
        raise typer.BadParameter("no .Civ6Save files found")

    for file in files:
        snapshot = parse_save(file, include_tiles=tiles)
        text = snapshot.model_dump_json(indent=indent)
        if out is None and len(files) == 1:
            typer.echo(text)
            continue
        target = out or Path(".")
        if len(files) > 1 or target.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            target = target / f"{file.stem}.json"
        target.write_text(text, encoding="utf-8")
        flag = f"  ({len(snapshot.warnings)} warnings)" if snapshot.warnings else ""
        typer.echo(f"{file.name} -> {target}  turn {snapshot.game.turn}{flag}", err=True)


@app.command()
def detect(
    saves: Annotated[list[Path], typer.Argument(help="Saves (.Civ6Save or parsed .json) of ONE game, or folders.")],
    out: Annotated[Path, typer.Option("--out", "-o", help="Event log JSON to write.")] = Path("events.json"),
    indent: Annotated[int | None, typer.Option(help="JSON indent; omit for compact output.")] = 2,
    show: Annotated[bool, typer.Option(help="Print every event's one-line summary.")] = False,
) -> None:
    """Detect events across a game's saves and write a numbered, citable event log."""
    from collections import Counter

    from .events.detect import MixedGamesError, detect_from_paths

    files: list[Path] = []
    for path in saves:
        if path.is_dir():
            found = sorted(path.glob("*.Civ6Save")) or sorted(path.glob("*.json"))
            files.extend(found)
        else:
            files.append(path)
    if not files:
        raise typer.BadParameter("no saves found")

    def progress(path: Path, snap) -> None:  # noqa: ANN001
        typer.echo(f"  read {path.name} (turn {snap.game.turn})", err=True)

    try:
        log = detect_from_paths(files, progress)
    except MixedGamesError as exc:
        raise typer.BadParameter(str(exc)) from exc
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(log.model_dump_json(indent=indent), encoding="utf-8")

    if show:
        for ev in log.events:
            typer.echo(f"{ev.id}  T{ev.turn:<4} {ev.summary}")
    counts = Counter(ev.type for ev in log.events)
    typer.echo(f"{len(log.events)} events -> {out}", err=True)
    typer.echo("  " + ", ".join(f"{t} {n}" for t, n in counts.most_common()), err=True)
    for note in log.notes:
        typer.echo(f"  note: {note}", err=True)


@app.command()
def story(
    events: Annotated[Path, typer.Argument(help="Event log written by `chronicle detect`.")],
    out: Annotated[Path, typer.Option("--out", "-o", help="Story plan JSON to write.")] = Path("story.json"),
    indent: Annotated[int | None, typer.Option(help="JSON indent; omit for compact output.")] = 2,
    show: Annotated[bool, typer.Option(help="Print the chapter outline.")] = False,
) -> None:
    """Score events, group them into storylines and plan one chapter per era."""
    from .events.model import EventLog
    from .story import build_story

    log = EventLog.model_validate_json(events.read_text(encoding="utf-8"))
    plan = build_story(log)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(plan.model_dump_json(indent=indent), encoding="utf-8")

    if show:
        by_id = {e.id: e for e in log.events}
        lines = {s.id: s for s in plan.storylines}
        facts = {f.id: f for f in plan.facts}
        for ch in plan.chapters:
            typer.echo(
                f"\nChapter {ch.number}: {ch.title} (turns {ch.turn_start}-{ch.turn_end}, {ch.event_count} events)"
            )
            for sid in ch.storylines:
                typer.echo(f"  {sid} [{lines[sid].importance:3}] {lines[sid].title}")
            for eid in ch.key_events:
                typer.echo(f"    {eid} [{plan.importance[eid]:3}] T{by_id[eid].turn:<4} {by_id[eid].summary}")
            for fid in ch.facts:
                typer.echo(f"    {fid} {facts[fid].text}")
    typer.echo(
        f"{len(plan.chapters)} chapters, {len(plan.storylines)} storylines, {len(plan.facts)} facts -> {out}", err=True
    )


@app.command()
def write(
    events: Annotated[Path, typer.Option(help="Event log from `chronicle detect`.")] = Path("events.json"),
    story_file: Annotated[Path, typer.Option("--story", help="Story plan from `chronicle story`.")] = Path(
        "story.json"
    ),
    out: Annotated[Path, typer.Option("--out", "-o", help="Book JSON to write (a .md copy is written too).")] = Path(
        "book.json"
    ),
    yes: Annotated[bool, typer.Option("--yes", help="Call the API. Without it, only estimate (free).")] = False,
    model: Annotated[str, typer.Option(help="Claude model.")] = "claude-opus-5-5",
    effort: Annotated[str, typer.Option(help="low, medium or high: more effort costs more.")] = "medium",
    max_cost: Annotated[float, typer.Option(help="Stop before spending more than this many US$.")] = 1.00,
) -> None:
    """Write one chapter per era with Claude. Estimates the cost first; spends money only with --yes."""
    from .events.model import EventLog
    from .story.model import Story
    from .write import Settings, WriteError, Writer
    from .write.render import to_markdown

    log = EventLog.model_validate_json(events.read_text(encoding="utf-8"))
    plan = Story.model_validate_json(story_file.read_text(encoding="utf-8"))
    writer = Writer(log, plan, Settings(model=model, effort=effort, max_cost=max_cost))
    try:
        estimates = writer.estimate()
    except WriteError as exc:
        raise typer.BadParameter(str(exc)) from exc

    typer.echo(f"Estimate for {model} at {effort} effort (token counting is free):")
    low = high = 0.0
    for row in estimates:
        lo, hi = row["cost"]
        low, high = low + lo, high + hi
        note = "cached, free" if row["cached"] else f"${lo:.3f}-${hi:.3f}"
        typer.echo(
            f"  Chapter {row['chapter']} ({row['era']}): {row['input_tokens']:,} tokens in, "
            f"~{row['output_tokens'][0]:,}-{row['output_tokens'][1]:,} out: {note}"
        )
    typer.echo(f"  Total: ${low:.2f}-${high:.2f} (cap ${max_cost:.2f})")
    if not yes:
        typer.echo("Nothing was sent. Run again with --yes to write the chapters.")
        return

    def progress(ch) -> None:  # noqa: ANN001
        kept = sum(len(p) for p in ch.paragraphs)
        how = "from cache, free" if ch.usage.cached else f"${ch.usage.cost_usd:.3f}"
        flag = "  NEEDS REVIEW" if ch.needs_review else ""
        typer.echo(
            f"  Chapter {ch.number}: {ch.title!r}: {kept} claims kept, {len(ch.rejected)} rejected, "
            f"{ch.usage.input_tokens:,} in / {ch.usage.output_tokens:,} out, {how}{flag}"
        )

    try:
        book = writer.write(progress, estimates)
    except WriteError as exc:
        typer.echo(f"Stopped: {exc}", err=True)
        raise typer.Exit(1) from exc
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(book.model_dump_json(indent=2), encoding="utf-8")
    out.with_suffix(".md").write_text(to_markdown(book, log, plan), encoding="utf-8")
    typer.echo(f"Spent ${book.total_cost_usd:.3f}. Wrote {out} and {out.with_suffix('.md')}")


@app.command()
def render(
    book_file: Annotated[Path, typer.Option("--book", help="Book from `chronicle write`.")] = Path("book.json"),
    events: Annotated[Path, typer.Option(help="Event log from `chronicle detect`.")] = Path("events.json"),
    story_file: Annotated[Path, typer.Option("--story", help="Story plan from `chronicle story`.")] = Path(
        "story.json"
    ),
    saves: Annotated[Path | None, typer.Option(help="Folder of the game's saves, for the era maps.")] = None,
    out: Annotated[
        list[Path],
        typer.Option("--out", "-o", help="File to write: .html, .pdf or .epub (repeat for several)."),
    ] = [Path("book.html")],  # noqa: B006
    browser: Annotated[
        Path | None, typer.Option(help="Chrome, Edge or Chromium to print the PDF with (found automatically).")
    ] = None,
) -> None:
    """Render the book with era maps and charts as a web page, PDF or EPUB. No API calls."""
    from .events.model import EventLog
    from .render import load_maps, render_book
    from .render.epub import write_epub
    from .render.pdf import PdfError, find_browser, html_to_pdf
    from .story.model import Story
    from .write.model import Book
    from .write.sources import refresh

    formats = {p.suffix.lower() for p in out}
    if not formats <= {".html", ".htm", ".pdf", ".epub"}:
        raise typer.BadParameter("output must end in .html, .pdf or .epub", param_hint="--out")
    try:
        pdf_browser = find_browser(browser) if ".pdf" in formats else None
    except PdfError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc

    book = Book.model_validate_json(book_file.read_text(encoding="utf-8"))
    log = EventLog.model_validate_json(events.read_text(encoding="utf-8"))
    plan = Story.model_validate_json(story_file.read_text(encoding="utf-8"))
    book, warnings = refresh(book, log, plan)
    for w in warnings:
        typer.echo(f"warning: {w}", err=True)
    maps = load_maps(saves, plan.chapters)

    for path in out:
        path.parent.mkdir(parents=True, exist_ok=True)
        kind = path.suffix.lower()
        if kind == ".pdf":
            try:
                html_to_pdf(render_book(book, log, plan, maps, for_print=True), path, pdf_browser)
            except PdfError as exc:
                typer.echo(f"error: {exc}", err=True)
                raise typer.Exit(1) from exc
        elif kind == ".epub":
            write_epub(book, log, plan, maps, path)
        else:
            path.write_text(render_book(book, log, plan, maps), encoding="utf-8")
        size = path.stat().st_size / 1024
        typer.echo(f"{len(book.chapters)} chapters, {len(maps)} maps -> {path} ({size:,.0f} KiB)", err=True)
