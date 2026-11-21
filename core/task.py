from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Optional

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

    # Pipeline artifacts (filled by core.py as steps complete)
    video_title: Optional[str] = None


class TaskFactory:
    @staticmethod
    def create(source: str, task_type: TaskType) -> Task:
        cleaned_source = source.strip()
        if not cleaned_source:
            raise ValueError("Task source cannot be empty.")

        # Checks to see if the source is valid depending on the task_type requested
        if task_type == TaskType.LOCAL_FILE:
            if not Path(cleaned_source).is_file():
                raise FileNotFoundError(f"Local file does not exist: '{cleaned_source}'")

        elif task_type == TaskType.YT_LINK:
            if not (cleaned_source.startswith("http://") or cleaned_source.startswith("https://")):
                raise ValueError(f"Invalid web URL: '{cleaned_source}'")

        else:
            raise ValueError(f"Unsupported task type: {task_type}")

        return Task(
            task_type=task_type,
            source=cleaned_source
        )