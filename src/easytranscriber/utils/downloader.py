from pathlib import Path
from typing import Callable
import yt_dlp

from easytranscriber.utils.converter import ensure_ffmpeg_available, sanitize_filename


def download_youtube_audio(
    url: str,
    output_dir: Path,
    output_stem: str | None = None,
    quiet: bool = False,
    progress_hook: Callable[[dict], None] | None = None,
) -> tuple[Path, str]:
    """Download YouTube audio as MP3 into output_dir and return (mp3_path, clean_title)."""
    ensure_ffmpeg_available()
    output_dir.mkdir(parents=True, exist_ok=True)

    # Template defines base name without extension; FFmpeg postprocessor appends .mp3
    out_template = str(output_dir / "%(id)s.%(ext)s")

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": out_template,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
        "quiet": quiet,
        "no_warnings": True,
        "noplaylist": True,
    }
    if progress_hook is not None:
        ydl_opts["progress_hooks"] = [progress_hook]

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        video_id = info.get("id") or "video"
        raw_title = info.get("title") or video_id

    initial_mp3 = output_dir / f"{video_id}.mp3"
    if not initial_mp3.exists():
        raise FileNotFoundError(f"Expected MP3 file not found at: {initial_mp3}")

    clean_title = sanitize_filename(output_stem or raw_title, fallback=video_id)
    final_mp3_path = output_dir / f"{clean_title}.mp3"
    final_mp3_path = initial_mp3.replace(final_mp3_path)

    return final_mp3_path.resolve(), clean_title
