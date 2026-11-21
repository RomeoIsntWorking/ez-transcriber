import os
import sys
from pathlib import Path
from typing import Optional
from utils.text_filter import filter_text


# TODO: I need to make this a little better tbh
if sys.platform == "win32":
    venv_site_packages = os.path.join(sys.prefix, "Lib", "site-packages")
    for subpath in [("nvidia", "cublas", "bin"), ("nvidia", "cudnn", "bin")]:
        bin_dir = os.path.join(venv_site_packages, *subpath)
        if os.path.exists(bin_dir):
            os.add_dll_directory(bin_dir)
            os.environ["PATH"] = f"{bin_dir};" + os.environ.get("PATH", "")

from faster_whisper import WhisperModel

def format_timestamp(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

def generate_srt(audio_path: Path,
                 srt_output_path: Path,
                 txt_output_path: Optional[Path],
                 model_name: str = "large-v3-turbo",
                 device: str = "cuda",
                 compute_type: str = "float16") -> tuple[Optional[Path], Optional[Path]]: # sub & transc.
    # Making sure the target directories exist before doing expensive model work
    if srt_output_path:
        srt_output_path.parent.mkdir(parents=True, exist_ok=True)
    if txt_output_path:
        txt_output_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"[Whisper] Loading {model_name} on {device}...")
    model = WhisperModel(model_name, device=device, compute_type=compute_type)

    print(f"Transcribing '{audio_path}'... This will take longer than Kotoba.")
    segments, info = model.transcribe(
        str(audio_path),
        language="ja", # You can make this something you can adjust later
        condition_on_previous_text=False
    )

    # Only opens the files requested
    srt_file = open(srt_output_path, "w", encoding="utf-8") if srt_output_path else None
    txt_file = open(txt_output_path, "w", encoding="utf-8") if txt_output_path else None

    try:
        for i, segment in enumerate(segments, start=1):
            text = segment.text.strip()
            text = filter_text(text)  # Cleans up text before loading into a sub
            if not text:
                continue

            start = format_timestamp(segment.start)
            end = format_timestamp(segment.end)
            print(f"[{start} --> {end}] {text}\n")

            # Write standard SubRip Subtitle format
            if srt_file:
                srt_file.write(f"{i}\n{start} --> {end}\n{text}\n\n")
            # Write clean readable text line-by-line
            if txt_file:
                txt_file.write(f"[{start} --> {end}] {text}\n")
    except Exception as e:
        # If writing or transcription fails midway, delete partial files
        if srt_file:
            srt_file.close()
            srt_output_path.unlink(missing_ok=True)
        if txt_file:
            txt_file.close()
            txt_output_path.unlink(missing_ok=True)
        raise e
    finally:
        # Always close opened handles
        if srt_file:
            srt_file.close()
        if txt_file:
            txt_file.close()

    # Return the tuple of created paths (or None if skipped)
    final_srt = srt_output_path.resolve() if srt_output_path else None
    final_txt = txt_output_path.resolve() if txt_output_path else None

    return final_srt, final_txt