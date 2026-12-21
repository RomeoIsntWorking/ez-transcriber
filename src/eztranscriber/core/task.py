from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}


class TaskType(Enum):
    YT_LINK = auto()
    LOCAL_FILE = auto()


class TaskStatus(Enum):
    PENDING = auto()
    DOWNLOADING = auto()
    CONVERTING = auto()
    TRANSCRIBING = auto()
    COMPLETED = auto()
    FAILED = auto()


def is_youtube_url(source: str) -> bool:
    parsed = urlparse(source.strip())
    host = (parsed.hostname or "").lower()
    return parsed.scheme in ("http", "https") and host in YOUTUBE_HOSTS


def detect_task_type(source: str) -> TaskType:
    """Infer whether a source string is a YouTube URL or a local file path."""
    cleaned = source.strip()
    if is_youtube_url(cleaned):
        return TaskType.YT_LINK
    return TaskType.LOCAL_FILE


@dataclass
class Task:
    task_type: TaskType
    source: str

    status: TaskStatus = TaskStatus.PENDING
    error_message: Optional[str] = None
    label: Optional[str] = None
    language: Optional[str] = None
    make_srt: Optional[bool] = None
    make_transcript: Optional[bool] = None
    keep_audio: Optional[bool] = None


class TaskFactory:
    @staticmethod
    def create(
        source: str,
        task_type: Optional[TaskType] = None,
        forced_status: Optional[TaskStatus] = None,
        error_message: Optional[str] = None,
        label: Optional[str] = None,
        language: Optional[str] = None,
        make_srt: Optional[bool] = None,
        make_transcript: Optional[bool] = None,
        keep_audio: Optional[bool] = None,
    ) -> Task:
        cleaned_source = source.strip()
        if not cleaned_source:
            raise ValueError("Task source cannot be empty.")

        resolved_type = task_type or detect_task_type(cleaned_source)

        # Skip source re-validation for tasks that already completed
        if forced_status != TaskStatus.COMPLETED:
            if resolved_type == TaskType.LOCAL_FILE:
                if not Path(cleaned_source).is_file():
                    raise FileNotFoundError(f"Local file does not exist: '{cleaned_source}'")

            elif resolved_type == TaskType.YT_LINK:
                if not is_youtube_url(cleaned_source):
                    raise ValueError(f"Invalid YouTube URL: '{cleaned_source}'")

            else:
                raise ValueError(f"Unsupported task type: {resolved_type}")

        cleaned_label = label.strip() if label and label.strip() else None
        cleaned_lang = language.strip() if language and language.strip() else None

        return Task(
            task_type=resolved_type,
            source=cleaned_source,
            status=forced_status or TaskStatus.PENDING,
            error_message=error_message,
            label=cleaned_label,
            language=cleaned_lang,
            make_srt=make_srt,
            make_transcript=make_transcript,
            keep_audio=keep_audio,
        )


