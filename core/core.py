from pathlib import Path
from typing import List, Optional

from core.task import Task, TaskStatus, TaskType
from utils.downloader import download_youtube_audio
from utils.converter import convert_file_path
from utils.transcriber import generate_srt
from utils.config import load_config, save_config

# from transcriber import generate_srt
# import yt_dlp

class PipelineCore:
    def __init__(self):
        self.queue: List[Task] = []
        self.config = load_config()

    
    # TODO: store loaded tasks in .json and checks for it on start up so the queueu persists after runtime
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
                    Path(self.config["temp_output_dir"]),)
                
            elif task.task_type == TaskType.LOCAL_FILE:
                task.status = TaskStatus.CONVERTING
                audio_file, clean_title = convert_file_path(
                    Path(task.source),
                    Path(self.config["temp_output_dir"])
                )

            
            task.status = TaskStatus.TRANSCRIBING
            subtitle_path, transcript_path = generate_srt(
                audio_file,
                Path(self.config["output_dir"]) / f"{clean_title}.srt",
                # TODO: Only generates transcripts when asked 
                Path(self.config["temp_output_dir"]) / f"{clean_title}.txt", 
                self.config["language"],
                self.config["model_name"],
                self.config["device"],
                self.config["compute_type"]
            )

            task.status = TaskStatus.COMPLETED
            print(f"[Core] Task succeeded: {clean_title}")

            # TODO: delete .mp3 file destination when complete unless requested

        except Exception as e:
            task.status = TaskStatus.FAILED
            task.error_message = str(e)
            print(f"[Core] Task failed: {e}")
        

    def finished_task_list(self) -> None:
        """Signals that all items in the queue have been processed and prints report."""
        succeeded = sum(1 for t in self.queue if t.status == TaskStatus.COMPLETED)
        failed = sum(1 for t in self.queue if t.status == TaskStatus.FAILED)

        print("\n================ BATCH FINISHED ================")
        print(f"Total: {len(self.queue)} | Completed: {succeeded} | Failed: {failed}")
        print("================================================\n")

        # TODO: Remove all files from temp folder, this keeps it clean when some files are left over during crashes

    def update_config(self, target_setting: str, new_setting):
        if target_setting not in self.config:
            raise ValueError("This is not a setting.")

        self.config[target_setting] = new_setting
        save_config(self.config)
        