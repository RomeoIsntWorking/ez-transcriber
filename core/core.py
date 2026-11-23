from pathlib import Path
from typing import List, Optional

from core.task import Task, TaskStatus, TaskType
from utils.downloader import download_youtube_audio
from utils.converter import convert_file_path
from utils.transcriber import generate_srt

# from transcriber import generate_srt
# import yt_dlp

class PipelineCore:
    def __init__(self):
        # We're hardcoding the output until we get .json and impl user request to be rememebered.
        self.output_dir = Path("outputs")
        self.queue: List[Task] = []

    def load_task(self, task: Task):
        self.queue.append(task)
        print(f"[Core] Enqueued task: {task.source} (Queue size: {len(self.queue)})")

    # Begins the batch processing of all tasks in the queue. Each task is processed sequentially.
    def process_task_list(self):
        if not self.queue:
            print("[Core] No tasks in queue to process.")
            return

        print(f"\n[Core] Starting batch run of {len(self.queue)} task(s)...")

        for index, task in enumerate(self.queue, start=1):
            if task.status != TaskStatus.PENDING:
                continue

            print(f"\n--- Processing Task {index}/{len(self.queue)}: {task.source} ---")
            self.process_task(task)

        self.finished_task_list()

    def process_task(self, task: Task) -> None:
        try:
            # Checks if it's a local file or YouTube link and converts it a .mp3 file
            if task.task_type == TaskType.YT_LINK:
                task.status = TaskStatus.DOWNLOADING
                audio_file, clean_title = download_youtube_audio(
                    task.source,
                    self.output_dir,)
                
            elif task.task_type == TaskType.LOCAL_FILE:
                task.status = TaskStatus.CONVERTING
                audio_file, clean_title = convert_file_path(
                    Path(task.source),
                    self.output_dir
                )

            
            task.status = TaskStatus.TRANSCRIBING
            subtitle_path, transcript_path = generate_srt(
                audio_file,
                self.output_dir / f"{clean_title}.srt",
                self.output_dir / f"{clean_title}.txt",
            )

            task.status = TaskStatus.COMPLETED
            print(f"[Core] Task succeeded: {clean_title}")

        except Exception as e:
            task.status = TaskStatus.FAILED
            task.error_message = str(e)
            print(f"[Core] Task failed: {e}")

    # TODO: Make sure it goes back to the original input prompt
    def finished_task_list(self) -> None:
        """Signals that all items in the queue have been processed and prints report."""
        succeeded = sum(1 for t in self.queue if t.status == TaskStatus.COMPLETED)
        failed = sum(1 for t in self.queue if t.status == TaskStatus.FAILED)

        print("\n================ BATCH FINISHED ================")
        print(f"Total: {len(self.queue)} | Completed: {succeeded} | Failed: {failed}")
        print("================================================\n")

        # Clear queue so next batch run starts fresh
        self.queue.clear()