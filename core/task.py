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


@dataclass
class Task:
    task_type: TaskType
    source: str

    status: TaskStatus = TaskStatus.PENDING
    error_message: Optional[str] = None

class TaskFactory:
    @staticmethod
    def create(
        source: str,
        task_type: TaskType,
        forced_status: Optional[TaskStatus] = None,
        error_message: Optional[str] = None,
    ) -> Task:
        cleaned_source = source.strip()
        if not cleaned_source:
            raise ValueError("Task source cannot be empty.")

        # Skip source re-validation for tasks that already completed
        if forced_status != TaskStatus.COMPLETED:
            if task_type == TaskType.LOCAL_FILE:
                if not Path(cleaned_source).is_file():
                    raise FileNotFoundError(f"Local file does not exist: '{cleaned_source}'")

            elif task_type == TaskType.YT_LINK:
                parsed = urlparse(cleaned_source)
                host = (parsed.hostname or "").lower()
                if parsed.scheme not in ("http", "https") or host not in YOUTUBE_HOSTS:
                    raise ValueError(f"Invalid YouTube URL: '{cleaned_source}'")

            else:
                raise ValueError(f"Unsupported task type: {task_type}")

        return Task(
            task_type=task_type,
            source=cleaned_source,
            status=forced_status or TaskStatus.PENDING,
            error_message=error_message,
        )

