import json
import logging
from pathlib import Path
from typing import List

from easytranscriber.core.task import Task, TaskFactory, TaskStatus, TaskType
from easytranscriber.utils.config import QUEUE_PATH

logger = logging.getLogger(__name__)

IN_PROGRESS_STATUSES = {
    TaskStatus.DOWNLOADING,
    TaskStatus.CONVERTING,
    TaskStatus.TRANSCRIBING,
}


def load_queue(queue_path: Path = QUEUE_PATH) -> List[Task]:
    if not queue_path.exists():
        return []

    try:
        with queue_path.open("r", encoding="utf-8") as f:
            raw_tasks = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []

    tasks: List[Task] = []
    for item in raw_tasks:
        try:
            status = TaskStatus[item["status"]]
            # Reset tasks that were interrupted mid-run so they retry on resume
            if status in IN_PROGRESS_STATUSES:
                status = TaskStatus.PENDING

            tasks.append(
                TaskFactory.create(
                    source=item["source"],
                    task_type=TaskType[item["task_type"]],
                    forced_status=status,
                    error_message=item.get("error_message"),
                    label=item.get("label"),
                    language=item.get("language"),
                    make_srt=item.get("make_srt"),
                    make_transcript=item.get("make_transcript"),
                    keep_audio=item.get("keep_audio"),
                )
            )
        except (KeyError, TypeError, ValueError, FileNotFoundError) as err:
            logger.warning("Skipped invalid saved task: %s", err)
            continue

    return tasks


def save_queue(queue: List[Task], queue_path: Path = QUEUE_PATH) -> None:
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = [
        {
            "task_type": task.task_type.name,
            "source": task.source,
            "status": task.status.name,
            "error_message": task.error_message,
            "label": task.label,
            "language": task.language,
            "make_srt": task.make_srt,
            "make_transcript": task.make_transcript,
            "keep_audio": task.keep_audio,
        }
        for task in queue
    ]

    temp_path = queue_path.with_suffix(".json.tmp")
    with temp_path.open("w", encoding="utf-8") as f:
        json.dump(serialized, f, indent=4, ensure_ascii=False)
    temp_path.replace(queue_path)
