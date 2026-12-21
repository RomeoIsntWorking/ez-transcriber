# EZTranscriber

A local audio transcription tool that uses ffmpeg or yt-dlp to extract audio and faster-whisper to transcribe that audio into a usable .srt file or a .txt transcript that you can use.

This tool was originally made for Japanese immersion, allowing users to transcribe native Japanese audio locally so they don't have to use YouTube's native subtitles or pay for any 3rd party service. But obviously, this can be useful in a lot more scenarios.

**Note: I'm not including a demo video, mainly because I don't want to and the tool is pretty easy to use once you install it. Might add one later or if someone makes a better one I'll just add it.**

![EZTranscriber Dashboard](https://raw.githubusercontent.com/RomeoIsntWorking/easy-transcriber/main/assets/Easy_Transcriber_Dashboard.png)

## Prerequisites

- **Python 3.11 – 3.14** 
- **`ffmpeg`** installed and available on your `PATH`.
- **Optional:** An NVIDIA GPU + drivers for CUDA acceleration (`[cuda]` extra).


## Installation

### 1. Install `uv` *(optional, recommended)*

You can install `eztranscriber` with [`uv`](https://docs.astral.sh/uv/), [`pipx`](https://pipx.pypa.io/), or plain `pip`:

- **`uv` (recommended):** no need to install Python manually (`uv` fetches `3.11–3.14` automatically), keeps `eztranscriber` in its own isolated environment, avoids conflicts with other packages, and lets you update hassle-free with a single command.
- **`pipx` / `pip`:** requires Python `3.11–3.14` already installed on `PATH`, and `pip` installs into your active environment where it can clash with other packages.

The steps below use `uv`:

- **Windows (PowerShell):**
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **macOS & Linux:**
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```
  *(Restart your terminal after installing so `uv` is available on `PATH`. On Linux/macOS you can also use your package manager, e.g. `brew install uv` or `sudo dnf install uv`.)*

### 2. Install `ffmpeg`

- **Windows (winget):**
  ```powershell
  winget install Gyan.FFmpeg
  ```
  *(Restart your terminal after installing so `ffmpeg` is added to `PATH`.)*
- **macOS (Homebrew):**
  ```bash
  brew install ffmpeg
  ```
- **Linux:**
  - Fedora: `sudo dnf install ffmpeg`
  - Ubuntu / Debian: `sudo apt install ffmpeg`
  - Arch: `sudo pacman -S ffmpeg`

### 3. Install `eztranscriber`

This registers both the **`eztranscriber`** and **`ezt`** commands globally.

#### Windows & Linux (with NVIDIA GPU / CUDA)

```bash
uv tool install --python 3.13 "eztranscriber[cuda]"
```

#### Windows, macOS, & Linux (CPU-only)

```bash
uv tool install --python 3.13 eztranscriber
```

> **Tip:** Passing `--python 3.13` ensures `uv` uses a compatible Python version even if your system defaults to Python 3.15+. If your Linux distro has `uv` Python downloads set to manual, run `uv python install 3.13` once first.

### 4. Verify your setup

```bash
ezt doctor
```

This checks Python, `ffmpeg`, whether CUDA or CPU was detected, and shows where your config and queue files live.

### Updating

Because YouTube changes frequently, updating keeps `yt-dlp` and `eztranscriber` working smoothly:

```bash
uv tool upgrade eztranscriber
```

Your saved settings and queue are stored outside the package environment and are never wiped on update.

### Uninstalling

```bash
uv tool uninstall eztranscriber
```

## Config & Cache Locations

Settings (`config.json`) and the saved queue (`queue.json`) are stored automatically in your OS standard folder:

- **Windows:** `%APPDATA%\eztranscriber\` (temp downloads: `%LOCALAPPDATA%\eztranscriber\Cache\temp_outputs\`)
- **macOS:** `~/Library/Application Support/eztranscriber/` (temp downloads: `~/Library/Caches/eztranscriber/temp_outputs/`)
- **Linux:** `~/.config/eztranscriber/` (temp downloads: `~/.cache/eztranscriber/temp_outputs/`)

On your first run, you'll be prompted once for where to save finished subtitles. That folder is remembered until you change it in `ezt config`.


## Configuration

Run `ezt config` to open the interactive settings menu (or update a single key with `ezt config --set <key>=<value>`).

| Setting | Default | Description |
| --- | --- | --- |
| `output_dir` | *(prompted once)* | Folder where finished `.srt`, `.txt`, and `.mp3` files are saved. |
| `keep_audio` | `false` | Keep the extracted `.mp3` file in `output_dir` after transcription. |
| `make_srt` | `true` | Save a `.srt` subtitle file. |
| `make_transcript` | `false` | Save a timestamped `.txt` transcript alongside (or instead of) `.srt`. |
| `language` | `auto` (`null`) | Language code (e.g. `en`, `ja`, `es`) or `auto` for automatic detection. |
| `selected_model` | `large-v3-turbo` | Whisper model to use (see table below). |
| `device` | `auto` | Compute device: `auto`, `cuda`, or `cpu`. |
| `compute_type` | `auto` | Precision: `auto`, `float16`, `int8`, `int8_float16`, or `float32`. |
| `banned_phrases` | `[]` | Optional list of hallucinated speaker labels or phrases to strip from output (`add` / `remove` / `suggested` / `clear` inside `ezt config`). |

### Model Sizes

| Model | Approx. VRAM (GPU) | Approx. RAM (CPU) | Notes |
| --- | --- | --- | --- |
| `large-v3-turbo` | ~6 GB | ~6–8 GB | Default; best speed & accuracy |
| `large-v3` | ~10 GB | ~10+ GB | Highest accuracy, slowest |
| `medium` | ~5 GB | ~5 GB | Balanced accuracy & speed |
| `small` | ~2 GB | ~2 GB | Fast & light, decent accuracy |
| `base` | ~1 GB | ~1 GB | Very fast, lower accuracy |
| `tiny` | ~1 GB | ~1 GB | Fastest, rough transcripts |

### Speed Estimates (`large-v3-turbo`)

Rough ballpark for transcribing a **10-minute video** *(actual speed varies with audio density, language, and thermals)*:

| Hardware | Mode | Est. Time (10-min video) | Notes |
| --- | --- | --- | --- |
| **GTX 1660 / RTX 2060 (6 GB)** | CUDA (`float16`) | ~1–2 min | Practical floor for GPU acceleration |
| **RTX 3060** | CUDA (`float16`) | ~30–60 sec | Great everyday performance |
| **RTX 4060** | CUDA (`float16`) | ~20–45 sec | Noticeably faster than 3060 |
| **RTX 5060** | CUDA (`float16`) | ~15–35 sec | Fastest of the 60-class cards |
| **MacBook Pro (M2–M4 Pro)** | CPU (`int8`) | ~4–10 min | `faster-whisper` runs on CPU on macOS (no Metal/MPS); `small` is much quicker (~1.5–3 min) |
| **Ryzen 5 / Core i5 (6–8 cores)** | CPU (`int8`) | ~8–15 min | Good fallback if you have an AMD/Intel GPU; `small` is recommended (~3–6 min) |

> **Disk space:** Models download once and are cached locally—`large-v3-turbo` is **~1.6 GB** (`large-v3` is ~3 GB, `small` is ~500 MB).

## License

This project is licensed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)**. See [LICENSE](LICENSE) for the full text.
