import logging
import shutil
from pathlib import Path
from typing import Any, Callable, List, Optional

from easytranscriber.core.task import Task, TaskFactory, TaskStatus, TaskType
from easytranscriber.utils.config import CONFIG_PATH, QUEUE_PATH, load_config, resolve_device_settings, save_config
from easytranscriber.utils.converter import convert_file_path
from easytranscriber.utils.downloader import download_youtube_audio
from easytranscriber.utils.queue_store import load_queue, save_queue
from easytranscriber.utils.transcriber import generate_srt

logger = logging.getLogger(__name__)


class PipelineCore:
    def __init__(
        self,
        config_path: Path = CONFIG_PATH,
        queue_path: Path = QUEUE_PATH,
        persist_queue: bool = True,
        quiet_downloads: bool = False,
        on_event: Optional[Callable[[str, dict[str, Any]], None]] = None,
        on_segment: Optional[Callable[[float, float, str, Optional[float]], None]] = None,
        on_download_progress: Optional[Callable[[dict], None]] = None,
    ):
        self.config_path = config_path
        self.queue_path = queue_path
        self.persist_queue = persist_queue
        self.quiet_downloads = quiet_downloads
        self.on_event = on_event
        self.on_segment = on_segment
        self.on_download_progress = on_download_progress

        self.config = load_config(config_path)
        self.queue: List[Task] = load_queue(queue_path) if persist_queue else []
        self._model = None
        self._model_key: Optional[tuple[str, str, str]] = None

        if self.queue:
            self._emit("queue_restored", count=len(self.queue))

    """Emit a pipeline event to the attached callback, if any."""
    def _emit(self, event: str, **data: Any) -> None:
        if self.on_event:
            self.on_event(event, data)


    def _save_queue(self) -> None:
        if self.persist_queue:
            save_queue(self.queue, self.queue_path)

    def _get_model(self):
        from faster_whisper import WhisperModel

        model_name = self.config["selected_model"]
        device, compute_type = resolve_device_settings(self.config)
        key = (model_name, device, compute_type)

        if self._model is None or self._model_key != key:
            self._emit(
                "model_loading",
                selected_model=model_name,
                device=device,
                compute_type=compute_type,
            )
            logger.info("Loading model '%s' on %s (%s)...", model_name, device, compute_type)
            self._model = WhisperModel(model_name, device=device, compute_type=compute_type)
            self._model_key = key

        return self._model, device, compute_type

    """Takes a task or tasks, validates source(s) via TaskFactory and append valid tasks to the queue."""
    def load_task(
        self,
        source: str | list[str],
        task_type: Optional[TaskType] = None,
        label: Optional[str] = None,
        language: Optional[str] = None,
        make_srt: Optional[bool] = None,
        make_transcript: Optional[bool] = None,
        keep_audio: Optional[bool] = None,
    ) -> list[Task]:
        sources = [source] if isinstance(source, str) else source
        added_tasks: list[Task] = []

        for item in sources:
            try:
                task = TaskFactory.create(
                    source=item,
                    task_type=task_type,
                    label=label if len(sources) == 1 else None,
                    language=language,
                    make_srt=make_srt,
                    make_transcript=make_transcript,
                    keep_audio=keep_audio,
                )
                self.queue.append(task)
                added_tasks.append(task)
                self._emit("task_enqueued", task=task, queue_size=len(self.queue))
                logger.info("Enqueued task: %s (Queue size: %d)", task.source, len(self.queue))
            except (ValueError, FileNotFoundError) as err:
                self._emit("task_skipped", source=item, error=str(err))
                logger.warning("Skipped '%s': %s", item, err)

        if added_tasks:
            self._save_queue()
        return added_tasks

    def process_task_list(self) -> dict[str, Any]:
        """Process all pending tasks in the queue sequentially and return a summary."""
        if not self.queue:
            self._emit("batch_empty")
            return {"total": 0, "completed": 0, "failed": 0, "outputs": []}

        total = len(self.queue)
        self._emit("batch_started", total=total)
        outputs: list[dict[str, Any]] = []

        for index, task in enumerate(self.queue, start=1):
            if task.status != TaskStatus.PENDING:
                continue

            result = self.process_task(task, index=index, total=total)
            outputs.append(result)

        summary = self.finished_task_list(outputs)
        return summary

    def process_task(
        self,
        task: Task,
        index: int = 1,
        total: int = 1,
    ) -> dict[str, Any]:
        raw_output_dir = self.config.get("output_dir")
        if not raw_output_dir or not str(raw_output_dir).strip():
            raise ValueError("Output directory is not configured. Set 'output_dir' before processing.")

        temp_dir = Path(self.config["temp_output_dir"])
        output_dir = Path(str(raw_output_dir))
        output_dir.mkdir(parents=True, exist_ok=True)
        temp_dir.mkdir(parents=True, exist_ok=True)

        audio_file: Optional[Path] = None
        clean_title: str = task.label or task.source
        keep_audio = self.config["keep_audio"] if task.keep_audio is None else task.keep_audio
        make_srt = (
            self.config.get("make_srt", True)
            if task.make_srt is None
            else task.make_srt
        )
        make_transcript = (
            self.config["make_transcript"]
            if task.make_transcript is None
            else task.make_transcript
        )
        if not make_srt and not make_transcript:
            raise ValueError("At least one output (SRT or transcript) must be enabled.")
        language = self.config["language"] if task.language is None else task.language

        try:
            if task.task_type == TaskType.YT_LINK:
                task.status = TaskStatus.DOWNLOADING
                self._save_queue()
                self._emit("task_status", task=task, index=index, total=total, title=clean_title)
                audio_file, clean_title = download_youtube_audio(
                    task.source,
                    temp_dir,
                    output_stem=task.label,
                    quiet=self.quiet_downloads,
                    progress_hook=self.on_download_progress,
                )

            elif task.task_type == TaskType.LOCAL_FILE:
                task.status = TaskStatus.CONVERTING
                self._save_queue()
                self._emit("task_status", task=task, index=index, total=total, title=clean_title)
                audio_file, clean_title = convert_file_path(
                    Path(task.source),
                    temp_dir,
                    output_stem=task.label,
                )

            if audio_file is None:
                raise RuntimeError(f"No audio file produced for task '{task.source}'.")

            task.status = TaskStatus.TRANSCRIBING
            self._save_queue()
            self._emit("task_status", task=task, index=index, total=total, title=clean_title)

            model, device, compute_type = self._get_model()

            srt_target = output_dir / f"{clean_title}.srt" if make_srt else None
            txt_target = output_dir / f"{clean_title}.txt" if make_transcript else None
            filter_edits: list[dict[str, Any]] = []

            subtitle_path, transcript_path = generate_srt(
                audio_path=audio_file,
                srt_output_path=srt_target,
                txt_output_path=txt_target,
                lang=language,
                model_name=self.config["selected_model"],
                device=device,
                compute_type=compute_type,
                banned_phrases=self.config.get("banned_phrases"),
                model=model,
                on_segment=self.on_segment,
                on_status=lambda msg: self._emit("status_message", message=msg),
                filter_log=filter_edits,
            )

            saved_audio_path: Optional[Path] = None
            if keep_audio:
                audio_dest = output_dir / f"{clean_title}.mp3"
                saved_audio_path = Path(shutil.move(str(audio_file), str(audio_dest))).resolve()
            else:
                audio_file.unlink(missing_ok=True)

            task.status = TaskStatus.COMPLETED
            self._save_queue()
            result = {
                "title": clean_title,
                "status": "completed",
                "srt": subtitle_path,
                "txt": transcript_path,
                "audio": saved_audio_path,
                "filter_edits": filter_edits,
                "error": None,
            }
            self._emit("task_completed", task=task, index=index, total=total, result=result)
            return result

        except Exception as e:
            task.status = TaskStatus.FAILED
            task.error_message = str(e)
            self._save_queue()
            result = {
                "title": clean_title,
                "status": "failed",
                "srt": None,
                "txt": None,
                "audio": None,
                "filter_edits": [],
                "error": str(e),
            }
            self._emit("task_failed", task=task, index=index, total=total, error=str(e))
            logger.error("Task failed (%s): %s", task.source, e)
            return result

    def finished_task_list(self, outputs: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        """Finalize the batch, clear queue, clean temp folder, and return a summary dict."""
        succeeded = sum(1 for t in self.queue if t.status == TaskStatus.COMPLETED)
        failed = sum(1 for t in self.queue if t.status == TaskStatus.FAILED)
        total = len(self.queue)

        summary = {
            "total": total,
            "completed": succeeded,
            "failed": failed,
            "outputs": outputs or [],
        }

        self.queue.clear()
        self._save_queue()
        self.clean_temp_folder()
        self._emit("batch_finished", summary=summary)
        return summary

    def update_config(self, target_setting: str, new_setting: Any) -> None:
        if target_setting not in self.config:
            raise ValueError(f"Unknown setting: '{target_setting}'")

        self.config[target_setting] = new_setting
        save_config(self.config, self.config_path)

    def clean_temp_folder(self) -> None:
        """Remove leftover temporary files from temp_output_dir safely."""
        temp_dir = Path(self.config["temp_output_dir"])
        if not temp_dir.exists() or not temp_dir.is_dir():
            return

        for item in temp_dir.iterdir():
            try:
                if item.is_file() or item.is_symlink():
                    item.unlink(missing_ok=True)
                elif item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
            except OSError as err:
                logger.warning("Could not remove temp item '%s': %s", item, err)

        