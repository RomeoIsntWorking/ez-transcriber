from pathlib import Path
import re
import shutil
import ffmpeg

ALLOWED_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm",
    ".mp3", ".wav", ".aac", ".ogg", ".flac", ".m4a",
}


def sanitize_filename(name: str, fallback: str = "untitled") -> str:
    """Remove filesystem-unsafe characters and normalize whitespace."""
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name)
    cleaned = " ".join(cleaned.split()).strip(" .")
    return cleaned or fallback


def ensure_ffmpeg_available() -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "ffmpeg not found on PATH. Install it (e.g. 'sudo dnf install ffmpeg', "
            "'sudo apt install ffmpeg', 'brew install ffmpeg', or 'winget install Gyan.FFmpeg')."
        )


def convert_file_path(
    path: Path,
    output_dir: Path,
    output_stem: str | None = None,
) -> tuple[Path, str]:
    """Convert a local media file into a temp MP3 without modifying the source file."""
    ensure_ffmpeg_available()

    if not path.is_file():
        raise FileNotFoundError(f"Local file does not exist: '{path}'")

    if path.suffix.lower() not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported format: '{path.suffix}'")

    output_dir.mkdir(parents=True, exist_ok=True)
    clean_title = sanitize_filename(output_stem or path.stem)
    output_path = output_dir / f"{clean_title}.mp3"

    # Never overwrite the input file if it happens to live in output_dir already
    if output_path.resolve() == path.resolve():
        output_path = output_dir / f"{clean_title}.tmp.mp3"

    # Copy MP3s directly instead of lossily re-encoding them
    if path.suffix.lower() == ".mp3":
        shutil.copy2(path, output_path)
        return output_path.resolve(), clean_title

    try:
        (
            ffmpeg
            .input(str(path))
            .output(str(output_path), vn=None, acodec="libmp3lame", audio_bitrate="192k")
            .run(overwrite_output=True, capture_stdout=True, capture_stderr=True)
        )
    except ffmpeg.Error as e:
        err = e.stderr.decode("utf-8", errors="ignore").strip() if e.stderr else "FFmpeg error"
        raise RuntimeError(f"FFmpeg failed on '{path.name}': {err}") from e

    return output_path.resolve(), clean_title
