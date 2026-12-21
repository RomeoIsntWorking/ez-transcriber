import ctypes
import os
import sys
from pathlib import Path
from typing import Callable, Optional
from easytranscriber.utils.text_filter import compile_patterns, filter_text_with_log


def _register_cuda_libs() -> None:
    """Expose venv-bundled NVIDIA CUDA/cuDNN libraries on Windows and Linux."""
    if sys.platform == "win32":
        venv_site_packages = Path(sys.prefix) / "Lib" / "site-packages"
        for subpath in [("nvidia", "cublas", "bin"), ("nvidia", "cudnn", "bin")]:
            bin_dir = venv_site_packages.joinpath(*subpath)
            if bin_dir.exists():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = f"{bin_dir};" + os.environ.get("PATH", "")
    elif sys.platform.startswith("linux"):
        py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}"
        site_packages = Path(sys.prefix) / "lib" / py_ver / "site-packages"
        libs = [
            site_packages / "nvidia" / "cublas" / "lib" / "libcublasLt.so.12",
            site_packages / "nvidia" / "cublas" / "lib" / "libcublas.so.12",
            site_packages / "nvidia" / "cudnn" / "lib" / "libcudnn.so.9",
        ]
        for lib in libs:
            if lib.exists():
                try:
                    ctypes.CDLL(str(lib), mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


_register_cuda_libs()

from faster_whisper import WhisperModel


def format_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp HH:MM:SS,mmm without millisecond rollover bugs."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def generate_srt(
    audio_path: Path,
    srt_output_path: Optional[Path],
    txt_output_path: Optional[Path],
    lang: Optional[str],
    model_name: str,
    device: str,
    compute_type: str,
    banned_phrases: Optional[list[str]] = None,
    model: Optional[WhisperModel] = None,
    on_segment: Optional[Callable[[float, float, str, Optional[float]], None]] = None,
    on_status: Optional[Callable[[str], None]] = None,
    filter_log: Optional[list[dict]] = None,
) -> tuple[Optional[Path], Optional[Path]]:
    """Transcribe audio_path to SRT (and optionally TXT).

    Returns (srt_path, txt_path) with None for any output that was not requested.
    """
    if srt_output_path:
        srt_output_path.parent.mkdir(parents=True, exist_ok=True)
    if txt_output_path:
        txt_output_path.parent.mkdir(parents=True, exist_ok=True)

    # Normalize language so "", "auto", or None triggers Whisper auto-detection
    normalized_lang = None if not lang or lang.strip().lower() == "auto" else lang.strip()

    if model is None:
        if on_status:
            on_status(f"Loading model '{model_name}' on {device} ({compute_type})...")
        model = WhisperModel(model_name, device=device, compute_type=compute_type)

    if on_status:
        on_status(f"Transcribing '{audio_path.name}'...")

    segments, info = model.transcribe(
        str(audio_path),
        language=normalized_lang,
        condition_on_previous_text=False,
    )
    duration = getattr(info, "duration", None)
    patterns = compile_patterns(banned_phrases)

    srt_file = open(srt_output_path, "w", encoding="utf-8") if srt_output_path else None
    txt_file = open(txt_output_path, "w", encoding="utf-8") if txt_output_path else None

    srt_index = 0
    try:
        for segment in segments:
            raw_text = segment.text.strip()
            text, removed = filter_text_with_log(raw_text, _patterns=patterns)
            start = format_timestamp(segment.start)
            end = format_timestamp(segment.end)

            if removed and filter_log is not None:
                filter_log.append(
                    {
                        "timestamp": f"{start} --> {end}",
                        "removed": removed,
                        "before": raw_text,
                        "after": text,
                    }
                )

            if not text:
                continue

            srt_index += 1

            if on_segment:
                on_segment(segment.start, segment.end, text, duration)

            if srt_file:
                srt_file.write(f"{srt_index}\n{start} --> {end}\n{text}\n\n")
            if txt_file:
                txt_file.write(f"[{start} --> {end}] {text}\n")
    except Exception:
        if srt_file:
            srt_file.close()
            srt_output_path.unlink(missing_ok=True)
        if txt_file:
            txt_file.close()
            txt_output_path.unlink(missing_ok=True)
        raise
    finally:
        if srt_file:
            srt_file.close()
        if txt_file:
            txt_file.close()

    final_srt = srt_output_path.resolve() if srt_output_path else None
    final_txt = txt_output_path.resolve() if txt_output_path else None
    return final_srt, final_txt
