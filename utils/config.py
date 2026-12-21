import json
import os
import sys
from pathlib import Path
from typing import Any

APP_NAME = "subtitlegenerator"


def get_config_dir(app_name: str = APP_NAME) -> Path:
    """Return the OS-standard directory for persistent config and queue files."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / app_name
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / app_name
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / app_name


def get_cache_dir(app_name: str = APP_NAME) -> Path:
    """Return the OS-standard directory for temporary downloads and conversions."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / app_name / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / app_name
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / app_name


CONFIG_PATH = get_config_dir() / "config.json"
QUEUE_PATH = get_config_dir() / "queue.json"
DEFAULT_TEMP_DIR = get_cache_dir() / "temp_outputs"


def detect_hardware() -> tuple[str, str]:
    """Detect whether CUDA is available for faster-whisper, otherwise fall back to CPU."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


DEFAULT_CONFIG: dict[str, Any] = {
    "temp_output_dir": str(DEFAULT_TEMP_DIR),
    "output_dir": None,  # Prompted on first run and persisted once chosen
    "keep_audio": False,
    "make_srt": True,
    "make_transcript": False,
    "language": None,  # None = auto-detect
    "selected_model": "large-v3-turbo",
    "device": "auto",  # "auto", "cuda", or "cpu"
    "compute_type": "auto",  # "auto", "float16", "int8", etc.
    "banned_phrases": [],
}


def resolve_device_settings(config: dict[str, Any]) -> tuple[str, str]:
    """Resolve 'auto' device/compute_type into concrete values."""
    device = config.get("device") or "auto"
    compute_type = config.get("compute_type") or "auto"

    if device == "auto" or compute_type == "auto":
        auto_device, auto_compute = detect_hardware()
        if device == "auto":
            device = auto_device
        if compute_type == "auto":
            compute_type = auto_compute if device == auto_device else (
                "float16" if device == "cuda" else "int8"
            )

    return device, compute_type


def load_config(config_path: Path = CONFIG_PATH) -> dict[str, Any]:
    if not config_path.exists():
        save_config(DEFAULT_CONFIG, config_path)
        return DEFAULT_CONFIG.copy()

    with config_path.open("r", encoding="utf-8") as f:
        saved = json.load(f)
    # Migrate legacy key if present in an older config.json
    if "model_name" in saved and "selected_model" not in saved:
        saved["selected_model"] = saved.pop("model_name")
    else:
        saved.pop("model_name", None)
    # Merge saved values over defaults so missing keys never crash the app
    return {**DEFAULT_CONFIG, **saved}


def save_config(data: dict[str, Any], config_path: Path = CONFIG_PATH) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
