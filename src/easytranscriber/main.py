import json
import logging
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table
from rich.text import Text

from easytranscriber.core.core import PipelineCore
from easytranscriber.core.task import TaskStatus
from easytranscriber.utils.config import CONFIG_PATH, DEFAULT_CONFIG, QUEUE_PATH, detect_hardware, load_config
from easytranscriber.utils.text_filter import compile_patterns

app = typer.Typer(
    name="easytranscriber",
    help="Download, convert, and transcribe YouTube videos or local media with faster-whisper.",
    no_args_is_help=False,
    add_completion=False,
)
console = Console()


def _configure_logging(verbose: bool) -> None:
    level = logging.INFO if verbose else logging.WARNING
    logging.basicConfig(level=level, format="[%(levelname)s] %(message)s")


def _prompt_output_dir(core: PipelineCore) -> Path:
    """Prompt the user for an output directory and persist it in config.json."""
    if not sys.stdin.isatty():
        console.print(
            "[red]Output directory is not set.[/red] "
            "Pass [bold]-o/--output[/bold] or run [bold]config --set output_dir=/path/to/dir[/bold]."
        )
        raise typer.Exit(code=1)

    while True:
        raw = typer.prompt("Where should finished subtitles be saved?").strip()
        if not raw:
            console.print("[yellow]Please enter a valid folder path.[/yellow]")
            continue

        chosen = Path(raw).expanduser().resolve()
        if chosen.exists() and not chosen.is_dir():
            console.print(f"[red]'{chosen}' is a file, not a folder.[/red]")
            continue

        try:
            chosen.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            console.print(f"[red]Could not create '{chosen}':[/red] {err}")
            continue

        core.update_config("output_dir", str(chosen))
        console.print(f"[green]Saved output directory:[/green] {chosen}")
        return chosen


def _ensure_output_dir(core: PipelineCore, output_override: Optional[Path]) -> None:
    """Use -o override, saved output_dir, or prompt once on first run."""
    if output_override is not None:
        resolved = output_override.expanduser().resolve()
        core.config["output_dir"] = str(resolved)
        return

    saved = core.config.get("output_dir")
    if saved and str(saved).strip():
        return

    _prompt_output_dir(core)


# Let's users apply temp setting overirdes for quick commands
def _apply_overrides(
    core: PipelineCore,
    output_dir: Optional[Path] = None,
    language: Optional[str] = None,
    model_name: Optional[str] = None,
    device: Optional[str] = None,
    compute_type: Optional[str] = None,
    make_srt: Optional[bool] = None,
    make_transcript: Optional[bool] = None,
    keep_audio: Optional[bool] = None,
) -> None:
    """Apply CLI flag overrides in memory without mutating config.json."""
    if output_dir is not None:
        core.config["output_dir"] = str(output_dir)
    if language is not None:
        core.config["language"] = None if language.lower() == "auto" else language
    if model_name is not None:
        core.config["selected_model"] = model_name
    if device is not None:
        core.config["device"] = device
    if compute_type is not None:
        core.config["compute_type"] = compute_type
    if make_srt is not None:
        core.config["make_srt"] = make_srt
    if make_transcript is not None:
        core.config["make_transcript"] = make_transcript
    if keep_audio is not None:
        core.config["keep_audio"] = keep_audio

# helper method that turns seconds into a MM:SS format
def _fmt_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


"""Runs core.process_task_list() with two Rich bars: overall queue and current video."""
def _run_with_progress(core: PipelineCore, verbose: bool) -> dict:
    queue_total = sum(1 for t in core.queue if t.status == TaskStatus.PENDING) or len(core.queue)
    done_count = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold cyan]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TextColumn("{task.fields[detail]}"),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    ) as progress:
        queue_bar = progress.add_task(
            "Queue",
            total=max(1, queue_total),
            completed=0,
            detail=f"0/{queue_total}",
        )
        video_bar = progress.add_task(
            "Preparing...",
            total=None,
            completed=0,
            detail="",
        )
        current_title = ""

        def on_event(event: str, data: dict) -> None:
            nonlocal done_count, current_title
            if event == "model_loading":
                progress.update(
                    video_bar,
                    description=f"Loading {data['selected_model']} ({data['device']})",
                    total=None,
                    completed=0,
                    detail="",
                )
            elif event == "task_status":
                task = data["task"]
                current_title = data["title"]
                stage = task.status.name.capitalize()
                progress.update(
                    video_bar,
                    description=stage,
                    total=None,
                    completed=0,
                    detail=current_title[:45],
                )
            elif event == "task_completed":
                done_count += 1
                res = data["result"]
                progress.update(
                    video_bar,
                    description="Done",
                    total=100,
                    completed=100,
                    detail=res["title"][:45],
                )
                progress.update(
                    queue_bar,
                    completed=done_count,
                    detail=f"{done_count}/{queue_total}",
                )
            elif event == "task_failed":
                done_count += 1
                progress.update(
                    queue_bar,
                    completed=done_count,
                    detail=f"{done_count}/{queue_total}",
                )
                console.print(f"[red]Failed:[/red] {data['error']}")

        def on_segment(start: float, end: float, text: str, duration: Optional[float]) -> None:
            if duration and duration > 0:
                clamped = min(end, duration)
                progress.update(
                    video_bar,
                    description="Transcribing",
                    total=duration,
                    completed=clamped,
                    detail=f"{_fmt_duration(clamped)} / {_fmt_duration(duration)}  {current_title[:30]}",
                )
            else:
                progress.update(
                    video_bar,
                    description="Transcribing",
                    total=None,
                    detail=f"{_fmt_duration(end)}  {current_title[:30]}",
                )
            if verbose:
                console.print(f"[dim][{start:7.2f}s -> {end:7.2f}s][/dim] {text}")

        def on_download_progress(d: dict) -> None:
            if d.get("status") == "downloading":
                total_bytes = d.get("total_bytes") or d.get("total_bytes_estimate")
                downloaded = d.get("downloaded_bytes")
                if total_bytes and downloaded is not None:
                    progress.update(
                        video_bar,
                        description="Downloading",
                        total=total_bytes,
                        completed=downloaded,
                        detail=current_title[:45],
                    )
            elif d.get("status") == "finished":
                progress.update(
                    video_bar,
                    description="Extracting audio...",
                    total=None,
                    completed=0,
                    detail=current_title[:45],
                )

        core.on_event = on_event
        core.on_segment = on_segment
        core.on_download_progress = on_download_progress
        core.quiet_downloads = not verbose

        return core.process_task_list()



"""Return a Rich Text with removed phrases highlighted in red."""
def _highlight_removed(before: str, removed: list[str]) -> Text:
    styled = Text(before)
    patterns = compile_patterns(removed)
    if patterns is None:
        return styled

    for pattern in patterns:
        for match in pattern.finditer(before):
            end = match.end()
            # Keep trailing whitespace unstyled so only the removed phrase turns red
            while end > match.start() and before[end - 1].isspace():
                end -= 1
            if end > match.start():
                styled.stylize("bold red", match.start(), end)
    return styled

"""Prints a summary of everything the orc did."""
def _print_summary(summary: dict) -> None:
    table = Table(title="Batch Summary", show_lines=False)
    table.add_column("Title", style="bold")
    table.add_column("Status")
    table.add_column("Outputs / Error", overflow="fold")

    for item in summary["outputs"]:
        if item["status"] == "completed":
            parts = []
            if item.get("srt"):
                parts.append(str(item["srt"]))
            if item.get("txt"):
                parts.append(str(item["txt"]))
            if item.get("audio"):
                parts.append(str(item["audio"]))
            table.add_row(item["title"], "[green]COMPLETED[/green]", "\n".join(parts))
        else:
            table.add_row(item["title"], "[red]FAILED[/red]", item.get("error") or "Unknown error")

    console.print()
    if summary["outputs"]:
        console.print(table)
    console.print(
        f"[bold]Total:[/bold] {summary['total']}  "
        f"[green]Completed:[/green] {summary['completed']}  "
        f"[red]Failed:[/red] {summary['failed']}"
    )

    edited_videos = [item for item in summary["outputs"] if item.get("filter_edits")]
    if edited_videos:
        console.print()
        for item in edited_videos:
            edits = item["filter_edits"]
            total_removed = sum(len(e["removed"]) for e in edits)
            log_table = Table(
                title=f"Banned Phrase Filter Log — {item['title']} ({total_removed} removal(s) across {len(edits)} line(s))",
                show_lines=True,
            )
            log_table.add_column("Timestamp", style="cyan", no_wrap=True)
            log_table.add_column("Removed", style="red")
            log_table.add_column("Line", overflow="fold")
            for edit in edits:
                log_table.add_row(
                    edit["timestamp"],
                    ", ".join(edit["removed"]),
                    _highlight_removed(edit["before"], edit["removed"]),
                )
            console.print(log_table)

"""Prints the queue of tasks and their status"""
def _print_queue(core: PipelineCore) -> None:
    if not core.queue:
        console.print("[dim]Queue is empty.[/dim]")
        return

    table = Table(title=f"Queued Tasks ({len(core.queue)})")
    table.add_column("#", style="dim", justify="right")
    table.add_column("Type")
    table.add_column("Label")
    table.add_column("Source", overflow="fold")
    table.add_column("Status")

    for i, task in enumerate(core.queue, start=1):
        status_style = "green" if task.status == TaskStatus.COMPLETED else (
            "red" if task.status == TaskStatus.FAILED else "cyan"
        )
        table.add_row(
            str(i),
            "YouTube" if task.task_type.name == "YT_LINK" else "Local",
            task.label or "[dim]auto[/dim]",
            task.source,
            f"[{status_style}]{task.status.name}[/{status_style}]",
        )

    console.print(table)



@app.command()
def run(
    source: str = typer.Argument(..., help="A YouTube URL or local media file."),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="Output directory for subtitles."),
    label: Optional[str] = typer.Option(None, "--label", help="Custom output filename."),
    language: Optional[str] = typer.Option(None, "-l", "--lang", help="Language code (e.g. 'en', 'ja') or 'auto'."),
    model: Optional[str] = typer.Option(None, "-m", "--model", help="Whisper model name (e.g. 'large-v3-turbo')."),
    device: Optional[str] = typer.Option(None, "--device", help="Device: 'auto', 'cuda', or 'cpu'."),
    compute_type: Optional[str] = typer.Option(None, "--compute-type", help="Compute type: 'auto', 'float16', 'int8'."),
    transcript: bool = typer.Option(False, "--transcript", help="Also save a timestamped .txt transcript."),
    transcript_only: bool = typer.Option(False, "--transcript-only", help="Save only the .txt transcript (skip .srt)."),
    keep_audio: bool = typer.Option(False, "--keep-audio", help="Keep the extracted .mp3 in the output folder."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Print transcribed lines and extra logs."),
) -> None:
    """Transcribe a single YouTube URL or local file immediately, skipping queues."""
    _configure_logging(verbose)

    core = PipelineCore(persist_queue=False, quiet_downloads=not verbose)
    _ensure_output_dir(core, output)
    _apply_overrides(
        core,
        output_dir=None,
        language=language,
        model_name=model,
        device=device,
        compute_type=compute_type,
        make_srt=False if transcript_only else None,
        make_transcript=True if (transcript or transcript_only) else None,
        keep_audio=True if keep_audio else None,
    )

    added = core.load_task(source, label=label)
    if not added:
        console.print("[red]Invalid source.[/red]")
        raise typer.Exit(code=1)

    summary = _run_with_progress(core, verbose=verbose)
    _print_summary(summary)
    if summary["failed"] > 0:
        raise typer.Exit(code=1)



@app.command()
def add(
    sources: list[str] = typer.Argument(..., help="One or more YouTube URLs or local media files to queue."),
    label: Optional[str] = typer.Option(None, "--label", help="Custom output filename (single source only)."),
    language: Optional[str] = typer.Option(None, "-l", "--lang", help="Language override (e.g. 'en', 'ja', 'auto')."),
    transcript: bool = typer.Option(False, "--transcript", help="Also save a timestamped .txt transcript."),
    transcript_only: bool = typer.Option(False, "--transcript-only", help="Save only the .txt transcript (skip .srt)."),
    keep_audio: bool = typer.Option(False, "--keep-audio", help="Keep the extracted .mp3 in the output folder."),
) -> None:
    """Add YouTube URLs or local files to the saved queue (queue.json) for later."""
    _configure_logging(verbose=False)
    if label and len(sources) > 1:
        console.print("[yellow]Warning:[/yellow] --label is ignored when multiple sources are provided.")
        label = None

    core = PipelineCore(persist_queue=True)
    added = core.load_task(
        sources,
        label=label,
        language=None if language and language.lower() == "auto" else language,
        make_srt=False if transcript_only else None,
        make_transcript=True if (transcript or transcript_only) else None,
        keep_audio=True if keep_audio else None,
    )
    if not added:
        console.print("[red]No valid sources were added to the queue.[/red]")
        raise typer.Exit(code=1)

    console.print(f"[green]Added {len(added)} task(s) to queue.json.[/green]")
    _print_queue(core)


@app.command()
def queue(
    clear: bool = typer.Option(False, "--clear", help="Remove all tasks from the saved queue."),
) -> None:
    """View or clear the saved batch queue (queue.json)."""
    core = PipelineCore(persist_queue=True)
    if clear:
        core.queue.clear()
        core._save_queue()
        console.print("[green]Cleared queue.json.[/green]")
        return

    _print_queue(core)


@app.command()
def batch(
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="Override output directory for this run."),
    language: Optional[str] = typer.Option(None, "-l", "--lang", help="Override default language for this run."),
    model: Optional[str] = typer.Option(None, "-m", "--model", help="Override Whisper model name for this run."),
    device: Optional[str] = typer.Option(None, "--device", help="Device: 'auto', 'cuda', or 'cpu'."),
    compute_type: Optional[str] = typer.Option(None, "--compute-type", help="Compute type: 'auto', 'float16', 'int8'."),
    transcript_only: bool = typer.Option(False, "--transcript-only", help="Save only .txt transcripts for this batch (skip .srt)."),
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Print transcribed lines and extra logs."),
) -> None:
    """Transcribe everything currently saved in queue.json."""
    _configure_logging(verbose)
    core = PipelineCore(persist_queue=True, quiet_downloads=not verbose)

    pending = [t for t in core.queue if t.status == TaskStatus.PENDING]
    if not pending:
        console.print("[yellow]Queue is empty.[/yellow] Add items first with [bold]add <url-or-file>[/bold].")
        raise typer.Exit(code=1)

    _ensure_output_dir(core, output)
    _apply_overrides(
        core,
        output_dir=None,
        language=language,
        model_name=model,
        device=device,
        compute_type=compute_type,
        make_srt=False if transcript_only else None,
        make_transcript=True if transcript_only else None,
    )

    console.print(f"[bold]Starting batch of {len(pending)} queued task(s)...[/bold]")
    summary = _run_with_progress(core, verbose=verbose)
    _print_summary(summary)
    if summary["failed"] > 0:
        raise typer.Exit(code=1)


CONFIG_OPTIONS: dict[str, list[tuple[str, object]]] = {
    "keep_audio": [("False", False), ("True", True)],
    "make_srt": [("True", True), ("False", False)],
    "make_transcript": [("False", False), ("True", True)],
    "language": [
        ("auto (detect)", None),
        ("en", "en"),
        ("ja", "ja"),
        ("es", "es"),
        ("fr", "fr"),
        ("de", "de"),
        ("zh", "zh"),
        ("ko", "ko"),
        ("Custom code...", "__custom__"),
    ],
    "selected_model": [
        ("large-v3-turbo — Best overall speed & accuracy (recommended, ~6 GB VRAM)", "large-v3-turbo"),
        ("large-v3       — Highest accuracy, slowest (~10 GB VRAM)", "large-v3"),
        ("medium         — Good balance of accuracy & speed (~5 GB VRAM)", "medium"),
        ("small          — Fast & light, decent accuracy (~2 GB VRAM)", "small"),
        ("base           — Very fast, lower accuracy (~1 GB VRAM)", "base"),
        ("tiny           — Fastest, rough transcripts (~1 GB VRAM)", "tiny"),
        ("Custom model...", "__custom__"),
    ],
    "device": [("auto", "auto"), ("cuda", "cuda"), ("cpu", "cpu")],
    "compute_type": [
        ("auto", "auto"),
        ("float16", "float16"),
        ("int8", "int8"),
        ("int8_float16", "int8_float16"),
        ("float32", "float32"),
    ],
    "banned_phrases": [
        ("Clear list ([])", []),
        ("Suggested (樋口, 深井, ヤンヤン, ひろゆき)", ["樋口", "深井", "ヤンヤン", "ひろゆき"]),
        ("Enter comma-separated phrases...", "__custom_list__"),
    ],
}


"""Format config keys cleanly for display (e.g. 'selected_model' -> 'Selected Model')."""
def _display_key(key: str) -> str:
    overrides = {
        "temp_output_dir": "Temp Output Dir",
        "output_dir": "Output Dir",
        "make_srt": "Make SRT",
    }
    return overrides.get(key, key.replace("_", " ").title())


def _display_value(key: str, value: object) -> str:
    if key == "language" and value is None:
        return "auto"
    if value is None:
        return "not set"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else "(none)"
    return str(value)


"""This comes from my testing, these names are from COTEN RAIDO, 
when the model hears Japanese males talking it can hallucinate these names into the subtitles."""
SUGGESTED_BANNED_PHRASES = ["樋口", "深井", "ヤンヤン", "ひろゆき"]


def _edit_banned_phrases_interactive(core: PipelineCore) -> None:
    """Interactive sub-menu for adding/removing banned phrases."""
    while True:
        phrases: list[str] = list(core.config.get("banned_phrases") or [])
        table = Table(
            title="Banned Phrases",
            box=box.ROUNDED,
            border_style="cyan",
            show_lines=False,
        )
        table.add_column("#", style="dim", justify="right")
        table.add_column("Phrase", style="bold yellow")
        if phrases:
            for idx, p in enumerate(phrases, start=1):
                table.add_row(str(idx), p)
        else:
            table.add_row("-", "[dim](none configured)[/dim]")

        console.print()
        console.print(table)
        console.print(
            Panel(
                "[bold cyan]add <phrase>[/bold cyan]  ·  "
                "[bold cyan]remove <phrase>[/bold cyan]  ·  "
                "[bold cyan]suggested[/bold cyan]  ·  "
                "[bold cyan]clear[/bold cyan]  ·  "
                "[dim]b / Enter (back)[/dim]",
                box=box.ROUNDED,
                border_style="dim",
            )
        )

        raw = typer.prompt("banned_phrases>", prompt_suffix=" ", default="", show_default=False).strip()
        if raw.lower() in ("", "b", "q", "quit", "back"):
            return

        lower = raw.lower()
        if lower == "clear":
            core.update_config("banned_phrases", [])
            console.print("[green]Cleared banned phrases.[/green]")
        elif lower == "suggested":
            merged = list(phrases)
            for p in SUGGESTED_BANNED_PHRASES:
                if p not in merged:
                    merged.append(p)
            core.update_config("banned_phrases", merged)
            console.print(f"[green]Added suggested phrases:[/green] {', '.join(SUGGESTED_BANNED_PHRASES)}")
        elif lower.startswith("add "):
            new_items = [p.strip() for p in raw[4:].split(",") if p.strip()]
            added = []
            for item in new_items:
                if item not in phrases:
                    phrases.append(item)
                    added.append(item)
            core.update_config("banned_phrases", phrases)
            if added:
                console.print(f"[green]Added:[/green] {', '.join(added)}")
            else:
                console.print("[yellow]Already in list (or empty).[/yellow]")
        elif lower.startswith("remove "):
            target = raw[7:].strip()
            if target in phrases:
                phrases.remove(target)
                core.update_config("banned_phrases", phrases)
                console.print(f"[green]Removed:[/green] {target}")
            else:
                console.print(f"[yellow]Not found in list:[/yellow] '{target}'")
        else:
            console.print("[red]Unknown action.[/red] Use 'add <phrase>', 'remove <phrase>', 'suggested', 'clear', or 'b'.")


def _edit_setting_interactive(core: PipelineCore, key: str) -> None:
    """Edit a single setting with numbered Rich options or folder input."""
    if key == "banned_phrases":
        _edit_banned_phrases_interactive(core)
        return

    current = _display_value(key, core.config[key])
    console.print(
        Panel(
            f"[bold cyan]{_display_key(key)}[/bold cyan]  [dim]Current:[/dim] [bold]{current}[/bold]",
            box=box.ROUNDED,
            border_style="cyan",
        )
    )

    if key in ("output_dir", "temp_output_dir"):
        raw = typer.prompt("New folder path (blank to cancel)", default="", show_default=False).strip()
        if not raw:
            return
        chosen = Path(raw).expanduser().resolve()
        if chosen.exists() and not chosen.is_dir():
            console.print(f"[red]'{chosen}' is a file, not a folder.[/red]")
            return
        try:
            chosen.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            console.print(f"[red]Could not create '{chosen}':[/red] {err}")
            return
        core.update_config(key, str(chosen))
        console.print(f"[green]Updated[/green] {_display_key(key)}: {chosen}")
        return

    options = CONFIG_OPTIONS.get(key, [])
    opt_table = Table(box=box.ROUNDED, border_style="dim", show_header=False)
    opt_table.add_column("#", style="bold cyan", justify="right")
    opt_table.add_column("Option")
    for idx, (label, _) in enumerate(options, start=1):
        opt_table.add_row(str(idx), label)
    console.print(opt_table)

    choice = typer.prompt("Select option number (blank to cancel)", default="", show_default=False).strip()
    if not choice:
        return

    if not choice.isdigit() or not (1 <= int(choice) <= len(options)):
        console.print("[red]Invalid option number.[/red]")
        return

    _, selected_value = options[int(choice) - 1]
    if selected_value == "__custom__":
        custom = typer.prompt(f"Enter custom value for {_display_key(key)}").strip()
        if not custom:
            return
        selected_value = custom
    elif selected_value == "__custom_list__":
        raw_list = typer.prompt("Enter phrases separated by commas").strip()
        selected_value = [p.strip() for p in raw_list.split(",") if p.strip()]

    core.update_config(key, selected_value)
    console.print(f"[green]Updated[/green] {_display_key(key)}: {_display_value(key, selected_value)}")


def _edit_config_interactive(core: PipelineCore) -> None:
    """Interactive settings menu loop styled with Rich tables."""
    keys = [k for k in core.config.keys() if k != "temp_output_dir"]
    while True:
        table = Table(
            title=f"Settings  [dim]({CONFIG_PATH})[/dim]",
            box=box.ROUNDED,
            border_style="cyan",
            show_lines=False,
        )
        table.add_column("#", style="bold cyan", justify="right")
        table.add_column("Setting", style="bold")
        table.add_column("Current Value", overflow="fold")

        for idx, key in enumerate(keys, start=1):
            val = _display_value(key, core.config[key])
            val_style = "yellow" if val == "not set" else ("dim" if val == "(none)" else "green")
            table.add_row(str(idx), _display_key(key), f"[{val_style}]{val}[/{val_style}]")

        console.print()
        console.print(table)

        selection = typer.prompt(
            "config> Setting number or name (b / Enter to go back)",
            prompt_suffix=" ",
            default="",
            show_default=False,
        ).strip()

        if selection.lower() in ("", "b", "back", "q", "quit", "exit"):
            break

        matched_key = None
        if selection.isdigit() and 1 <= int(selection) <= len(keys):
            matched_key = keys[int(selection) - 1]
        else:
            sel_lower = selection.lower()
            matched_key = next(
                (k for k in keys if k.lower() == sel_lower or _display_key(k).lower() == sel_lower),
                None,
            )

        if not matched_key:
            console.print(f"[red]Unknown setting:[/red] '{selection}'")
            continue

        _edit_setting_interactive(core, matched_key)


@app.command()
def config(
    set_value: Optional[str] = typer.Option(None, "--set", help="Update a setting as key=value (JSON values supported)."),
) -> None:
    """View or interactively edit settings in config.json."""
    core = PipelineCore(persist_queue=False)
    if set_value is not None:
        if "=" not in set_value:
            console.print("[red]Expected format:[/red] --set key=value")
            raise typer.Exit(code=1)
        key, raw_val = set_value.split("=", 1)
        key = key.strip()
        try:
            parsed_val = json.loads(raw_val)
        except json.JSONDecodeError:
            parsed_val = raw_val.strip()
        try:
            core.update_config(key, parsed_val)
            console.print(f"[green]Updated[/green] {key} = {parsed_val!r}")
        except ValueError as err:
            console.print(f"[red]{err}[/red]")
            raise typer.Exit(code=1)
        return

    if sys.stdin.isatty():
        _edit_config_interactive(core)
        return

    console.print(Panel(json.dumps(core.config, indent=4, ensure_ascii=False), title=str(CONFIG_PATH)))


@app.command()
def doctor() -> None:
    """Check system dependencies (Python, ffmpeg, CUDA/CPU) and print setup hints."""
    ffmpeg_path = shutil.which("ffmpeg")
    device, compute_type = detect_hardware()

    table = Table(title="Environment Check")
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Details")

    table.add_row("Python", "[green]OK[/green]", sys.version.split()[0])
    if ffmpeg_path:
        table.add_row("ffmpeg", "[green]OK[/green]", ffmpeg_path)
    else:
        table.add_row(
            "ffmpeg",
            "[red]MISSING[/red]",
            "Install via dnf/apt/brew or 'winget install Gyan.FFmpeg'",
        )

    hw_style = "green" if device == "cuda" else "yellow"
    table.add_row("Compute", f"[{hw_style}]{device.upper()}[/{hw_style}]", f"Default compute_type: {compute_type}")

    if CONFIG_PATH.exists():
        cfg = load_config(CONFIG_PATH)
        out_dir = cfg.get("output_dir")
        out_status = "[green]SET[/green]" if out_dir else "[yellow]NOT SET[/yellow]"
        out_detail = str(out_dir) if out_dir else "Will prompt on first run"
        table.add_row("output_dir", out_status, out_detail)
        table.add_row("config.json", "[green]FOUND[/green]", str(CONFIG_PATH))
    else:
        table.add_row("output_dir", "[yellow]NOT SET[/yellow]", "Will prompt on first run")
        table.add_row("config.json", "[dim]not yet created[/dim]", str(CONFIG_PATH))
    table.add_row("queue.json", "[green]FOUND[/green]" if QUEUE_PATH.exists() else "[dim]empty[/dim]", str(QUEUE_PATH))

    console.print(table)


def _prompt_output_mode() -> tuple[bool, bool]:
    """Prompt for output mode and return (transcript, transcript_only) flags."""
    mode_table = Table(box=box.ROUNDED, border_style="dim", show_header=False)
    mode_table.add_column("#", style="bold cyan", justify="right")
    mode_table.add_column("Output Mode")
    mode_table.add_row("1", "Config default")
    mode_table.add_row("2", "Transcript only (.txt)")
    mode_table.add_row("3", "Both (.srt + .txt)")
    console.print(mode_table)

    mode = typer.prompt("Select mode (1-3)", default="1", show_default=False).strip()
    if mode == "2":
        return False, True
    if mode == "3":
        return True, False
    return False, False


def _render_status_banner(subtitle: str = "") -> None:
    """Render a clean Rich header showing live model, language, output_dir, and queue size."""
    cfg = load_config(CONFIG_PATH) if CONFIG_PATH.exists() else DEFAULT_CONFIG
    queued = len(PipelineCore(persist_queue=True).queue) if QUEUE_PATH.exists() else 0
    out_dir = cfg.get("output_dir") or "not set"
    lang = cfg.get("language") or "auto"
    model = cfg.get("selected_model", "large-v3-turbo")

    title_line = "[bold cyan]EasyTranscriber[/bold cyan]"
    if subtitle:
        title_line += f"  [dim]›[/dim]  [bold]{subtitle}[/bold]"
    status_line = (
        f"[dim]Model:[/dim] [white]{model}[/white]   "
        f"[dim]Lang:[/dim] [white]{lang}[/white]   "
        f"[dim]Queue:[/dim] [bold yellow]{queued}[/bold yellow]   "
        f"[dim]Output:[/dim] [white]{out_dir}[/white]"
    )
    console.print(Panel(f"{title_line}\n{status_line}", box=box.ROUNDED, border_style="cyan"))


def _menu_run() -> None:
    """Stay inside the single-transcription menu until the user chooses to go back."""
    while True:
        console.print()
        _render_status_banner("Single Transcription")
        source = typer.prompt(
            "run> YouTube URL or local file path (b / Enter to go back)",
            prompt_suffix=" ",
            default="",
            show_default=False,
        ).strip()
        if source.lower() in ("", "b", "back", "q", "quit"):
            return

        label = typer.prompt("Custom label (blank for auto)", default="", show_default=False).strip() or None
        lang = typer.prompt("Language override (e.g. en, ja, auto; blank for default)", default="", show_default=False).strip() or None
        transcript, transcript_only = _prompt_output_mode()

        try:
            run(
                source=source,
                output=None,
                label=label,
                language=lang,
                model=None,
                device=None,
                compute_type=None,
                transcript=transcript,
                transcript_only=transcript_only,
                keep_audio=False,
                verbose=False,
            )
        except (typer.Exit, typer.Abort, KeyboardInterrupt):
            continue


def _menu_add() -> None:
    """Stay inside the queue-adding menu so users can queue multiple items back-to-back."""
    while True:
        console.print()
        _render_status_banner("Add to Queue")
        _print_queue(PipelineCore(persist_queue=True))

        source = typer.prompt(
            "\nadd> YouTube URL or local file path (b / Enter to go back)",
            prompt_suffix=" ",
            default="",
            show_default=False,
        ).strip()
        if source.lower() in ("", "b", "back", "q", "quit"):
            return

        label = typer.prompt("Custom label (blank for auto)", default="", show_default=False).strip() or None
        lang = typer.prompt("Language override (e.g. en, ja, auto; blank for default)", default="", show_default=False).strip() or None
        transcript, transcript_only = _prompt_output_mode()

        try:
            add(
                sources=[source],
                label=label,
                language=lang,
                transcript=transcript,
                transcript_only=transcript_only,
                keep_audio=False,
            )
        except (typer.Exit, typer.Abort, KeyboardInterrupt):
            continue


def _menu_queue() -> None:
    """Interactive queue manager loop (view, add, remove by #, clear, or run batch)."""
    while True:
        console.print()
        _render_status_banner("Queue Manager")
        core = PipelineCore(persist_queue=True)
        _print_queue(core)
        console.print(
            Panel(
                "[bold cyan]add[/bold cyan]  ·  "
                "[bold cyan]remove <#>[/bold cyan]  ·  "
                "[bold cyan]clear[/bold cyan]  ·  "
                "[bold cyan]batch[/bold cyan]  ·  "
                "[dim]b / Enter (back)[/dim]",
                box=box.ROUNDED,
                border_style="dim",
            )
        )

        action = typer.prompt("queue>", prompt_suffix=" ", default="", show_default=False).strip()
        lower = action.lower()
        if lower in ("", "b", "back", "q", "quit"):
            return
        if lower == "add":
            _menu_add()
        elif lower == "clear":
            if not core.queue:
                console.print("[dim]Queue is already empty.[/dim]")
            elif typer.confirm("Clear all items from queue.json?", default=False):
                queue(clear=True)
        elif lower == "batch":
            try:
                batch(
                    output=None,
                    language=None,
                    model=None,
                    device=None,
                    compute_type=None,
                    transcript_only=False,
                    verbose=False,
                )
            except (typer.Exit, typer.Abort, KeyboardInterrupt):
                continue
        elif lower.startswith("remove "):
            raw_idx = action[7:].strip()
            if not raw_idx.isdigit() or not (1 <= int(raw_idx) <= len(core.queue)):
                console.print(f"[red]Invalid item number:[/red] '{raw_idx}'")
                continue
            removed = core.queue.pop(int(raw_idx) - 1)
            core._save_queue()
            console.print(f"[green]Removed:[/green] {removed.label or removed.source}")
        else:
            console.print("[red]Unknown action.[/red] Use 'add', 'remove <#>', 'clear', 'batch', or 'b'.")


def _menu_syntax() -> None:
    """Display a Rich CLI syntax and flag cheat sheet."""
    console.clear()
    _render_status_banner("CLI Syntax & Flags")

    cmd_table = Table(title="Direct Commands  [dim](use 'easyt' or 'easytranscriber')[/dim]", box=box.ROUNDED, border_style="cyan")
    cmd_table.add_column("Command", style="bold cyan", no_wrap=True)
    cmd_table.add_column("What it does")
    cmd_table.add_row("easyt", "Open this interactive dashboard")
    cmd_table.add_row("easyt run <source>", "Transcribe one YouTube URL or local file immediately")
    cmd_table.add_row("easyt add <source...>", "Add one or more URLs / local files to queue.json")
    cmd_table.add_row("easyt queue [--clear]", "View or clear the saved queue")
    cmd_table.add_row("easyt batch", "Transcribe everything pending in queue.json")
    cmd_table.add_row("easyt config [--set k=v]", "Open settings menu or update one setting directly")
    cmd_table.add_row("easyt doctor", "Check Python, ffmpeg, CUDA/CPU, and file paths")
    console.print(cmd_table)

    flag_table = Table(title="Common Flags  [dim](for run / add / batch)[/dim]", box=box.ROUNDED, border_style="dim")
    flag_table.add_column("Flag", style="bold yellow", no_wrap=True)
    flag_table.add_column("Description")
    flag_table.add_row("-o, --output <dir>", "Override output directory for this run")
    flag_table.add_row("--label <name>", "Custom output filename (single source)")
    flag_table.add_row("-l, --lang <code>", "Language code (en, ja, es...) or 'auto'")
    flag_table.add_row("-m, --model <name>", "Whisper model (large-v3-turbo, small, etc.)")
    flag_table.add_row("--transcript", "Also save a timestamped .txt transcript")
    flag_table.add_row("--transcript-only", "Save ONLY the .txt transcript (skip .srt)")
    flag_table.add_row("--keep-audio", "Keep the extracted .mp3 in the output folder")
    flag_table.add_row("--device / --compute-type", "Override hardware (cuda/cpu, float16/int8)")
    flag_table.add_row("-v, --verbose", "Print live transcribed lines and extra logs")
    console.print(flag_table)

    console.print(
        Panel(
            "[dim]# Quick examples[/dim]\n"
            "[bold]easyt run[/bold] https://youtu.be/VIDEO_ID -l ja --label ep01\n"
            "[bold]easyt run[/bold] lecture.mp4 --transcript-only\n"
            "[bold]easyt add[/bold] clip1.mp4 https://youtu.be/VIDEO_ID && [bold]easyt batch[/bold]",
            title="Examples",
            box=box.ROUNDED,
            border_style="dim",
        )
    )
    typer.prompt("\nPress Enter to return to menu", default="", show_default=False)


def _interactive_shell() -> None:
    """Interactive Rich menu loop launched when running 'easyt' / 'easytranscriber' with no arguments."""
    menu_items = [
        ("1", "run", "Transcribe a single YouTube URL or local file now"),
        ("2", "add", "Add YouTube URLs or local files to the queue"),
        ("3", "queue", "View, remove, or clear queued items"),
        ("4", "batch", "Transcribe everything currently in the queue"),
        ("5", "config", "Edit settings (model, language, output dir, banned phrases)"),
        ("6", "doctor", "Check Python, ffmpeg, and CUDA/CPU"),
        ("7", "syntax", "CLI commands, flags, and usage cheat sheet"),
        ("q", "exit", "Exit EasyTranscriber"),
    ]
    menu_map = {num: name for num, name, _ in menu_items if num != "q"}

    while True:
        console.clear()
        _render_status_banner("Main Menu")

        menu_table = Table(box=box.ROUNDED, border_style="dim", show_header=True)
        menu_table.add_column("#", style="bold cyan", justify="right", width=3)
        menu_table.add_column("Command", style="bold white", width=10)
        menu_table.add_column("Description", style="dim")
        for num, name, desc in menu_items:
            style = "dim" if num == "q" else ""
            menu_table.add_row(num, name, desc, style=style)
        console.print(menu_table)

        try:
            choice = typer.prompt("easyt>", prompt_suffix=" ", default="", show_default=False).strip().lower()
        except (typer.Abort, KeyboardInterrupt, EOFError):
            console.print("\n[dim]Exiting EasyTranscriber...[/dim]")
            break

        if choice in ("q", "quit", "exit"):
            console.print("[dim]Exiting EasyTranscriber...[/dim]")
            break
        if not choice:
            continue

        cmd = menu_map.get(choice, choice)

        try:
            if cmd == "run":
                _menu_run()
            elif cmd == "add":
                _menu_add()
            elif cmd == "queue":
                _menu_queue()
            elif cmd == "batch":
                console.print()
                _render_status_banner("Batch Run")
                batch(
                    output=None,
                    language=None,
                    model=None,
                    device=None,
                    compute_type=None,
                    transcript_only=False,
                    verbose=False,
                )
                typer.prompt("\nPress Enter to return to menu", default="", show_default=False)
            elif cmd == "config":
                core = PipelineCore(persist_queue=False)
                _edit_config_interactive(core)
            elif cmd == "doctor":
                console.print()
                doctor()
                typer.prompt("\nPress Enter to return to menu", default="", show_default=False)
            elif cmd == "syntax":
                _menu_syntax()
            else:
                console.print(f"[red]Unknown command:[/red] '{choice}'. Enter 1-7, a command name, or 'q'.")
                typer.prompt("Press Enter to continue", default="", show_default=False)
        except (typer.Exit, typer.Abort, KeyboardInterrupt):
            typer.prompt("\nPress Enter to return to menu", default="", show_default=False)
            continue


@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Launch interactive mode when run with no command; otherwise run the subcommand directly."""
    if ctx.invoked_subcommand is not None:
        return
    if not sys.stdin.isatty():
        typer.echo(ctx.get_help())
        raise typer.Exit()
    _interactive_shell()


if __name__ == "__main__":
    app()
