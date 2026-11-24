import json
from pathlib import Path

DEFAULT_CONFIG ={
    "temp_output_dir": "outputs", # This will be where the downloads go by default on runtime
    "output_dir": "outputs", # This is the desired output dir the user chooses, if it default we won't proceed...
    "keep_audio": False,
    "make_transcript": False,
    "language": "ja",
    "model_name": "large-v3-turbo",
    "device": "cuda",
    "compute_type": "float16"
}

# TODO: Make different sets of settings for whisper, cuda, cpu, different system etc.

def load_config(config_path: Path = Path("config.json")) -> dict:
    if not config_path.exists():
        save_config(DEFAULT_CONFIG, config_path)
        return DEFAULT_CONFIG.copy()

    with config_path.open("r", encoding="utf-8") as f:
        # Merge saved values over defaults so missing keys never crash the app
        return {**DEFAULT_CONFIG, **json.load(f)}

def save_config(data: dict, config_path: Path = Path("config.json")) -> None:
    with config_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)