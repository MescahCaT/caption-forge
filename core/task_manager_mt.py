from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from pathlib import Path
from typing import Callable
from core.models import Task
from core.media_processor import ImageProcessor, VideoProcessor
from core.output_handler import OutputHandler
from utils.file_utils import is_image, is_video

class TaskManagerMT:

    @staticmethod
    def execute_tasks_parallel(
        tasks: list[Task],
        output_dir: str,
        callback: Callable[[int, int, str], None] = None,
        max_workers: int = 4,
        task_callback: Callable[[Task, bool, str], None] = None
    ) -> list[str]:
        output_path = Path(output_dir)
        results = []
        completed = 0

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(
                    TaskManagerMT._process_single_task,
                    task,
                    output_path
                ): task for task in tasks
            }

            for future in as_completed(futures):
                completed += 1
                task = futures.pop(future)
                try:
                    result = future.result()
                except Exception as e:
                    detail = str(e).strip() or type(e).__name__
                    if task_callback:
                        task_callback(task, False, detail)
                    if callback:
                        callback(completed, len(tasks), f'失败: {task.output_name} - {detail}')
                else:
                    results.append(result)
                    if task_callback:
                        task_callback(task, True, result)
                    if callback:
                        callback(completed, len(tasks), f'完成: {task.output_name}')

        return results

    @staticmethod
    def _process_single_task(task: Task, output_path: Path) -> str:
        output_path = OutputHandler.create_output_directory(task.output_dir or str(output_path))
        output_file = OutputHandler.reserve_output_path(output_path, task.output_name)
        try:
            TaskManagerMT._write_task(task, output_file)
        except Exception as error:
            detail = OutputHandler.cleanup_failed_output(output_file, error)
            raise RuntimeError(detail) from error
        return str(output_file)

    @staticmethod
    def _write_task(task: Task, output_file: Path):
        if task.canvas_size:
            with closing(ImageProcessor.create_text_image(
                task.canvas_size, task.canvas_color, task.text, task.style, task.position
            )) as processed_image:
                OutputHandler.save_image(processed_image, str(output_file))

        elif is_image(task.media_path):
            with closing(ImageProcessor.draw_text_on_image(
                task.media_path,
                task.text,
                task.style,
                task.position
            )) as processed_image:
                OutputHandler.save_image(processed_image, str(output_file))

        elif is_video(task.media_path):
            VideoProcessor.add_text_to_video(
                task.media_path,
                task.text,
                task.style,
                task.position,
                str(output_file),
                music_path=task.music_path,
                original_volume=task.original_volume,
                music_volume=task.music_volume
            )

        else:
            raise ValueError("不支持的素材格式")

