from pathlib import Path
import ffmpeg
import re

# Takes a file path, checks if it's an allowed format, then runs ffmpeg to convert it to mp3 and returns the new file path
# If it's an mp3 already, it just returns the original path
def convert_file_path(path: Path, output_dir: Path) -> tuple[Path, str]: # Path & Title
    allowed_extensions = [".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".mp3", ".wav", ".aac", ".ogg"]

    if not path.is_file():
        raise ValueError(f"{path} is not a valid file path, plese try check and try again.")

    # TODO: I need find out what happens when we feed an .mp3 
    # I don't wanna use the source as a ref since we can delete it by mistake, I'd rather make a copy
    # and work with that, keeping the pipeline the same regardless
    
    if path.suffix.lower() not in allowed_extensions:
        raise ValueError(f"Unsupported format: '{path.suffix}'")
    
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_title = re.sub(r'[\\/*?:"<>|]', "", path.stem).strip() or "untitled"
    output_path = output_dir / f"{clean_title}.mp3"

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