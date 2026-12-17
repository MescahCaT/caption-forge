import random
from contextlib import closing
from datetime import datetime
from typing import Callable
from core.models import Task, TaskMode, TextStyle
from core.media_processor import ImageProcessor, VideoProcessor
from core.output_handler import OutputHandler
from utils.file_utils import is_image, is_video

class TaskManager:

    @staticmethod
    def create_text_tasks(texts, size, background, style, position, mode=TaskMode.ONE_TO_ONE,
                          reference_text=None, naming=None):
        if not texts:
            return []
        if mode == TaskMode.SINGLE_COPY:
            output_texts = [texts[0]] * len(texts)
        elif mode == TaskMode.RANDOM_MATCH:
            output_texts = texts.copy()
            random.shuffle(output_texts)
        else:
            output_texts = texts
        reference_text = reference_text if reference_text is not None else output_texts[0]
        reference_style, _ = ImageProcessor.fit_text_style(size, reference_text, style)
        reference_position = ImageProcessor.center_text_position(size, reference_text, reference_style)
        offset = (position[0] - reference_position[0], position[1] - reference_position[1])
        tasks = []
        timestamp = datetime.now()
        for index, text in enumerate(output_texts, 1):
            output_name = OutputHandler.generate_text_filename(index, text, naming, timestamp)
            fitted_style, _ = ImageProcessor.fit_text_style(size, text, style)
            text_center = ImageProcessor.center_text_position(size, text, fitted_style)
            centered_position = (text_center[0] + offset[0], text_center[1] + offset[1])
            tasks.append(Task('', text, fitted_style, centered_position, output_name, size, background))
        return tasks

    @staticmethod
    def create_tasks(
        texts: list[str],
        media_files: list[str],
        mode: TaskMode,
        style: TextStyle,
        position: tuple[int, int],
        naming=None
    ) -> list[Task]:
        """创建任务列表"""
        tasks = []
        timestamp = datetime.now()

        if mode == TaskMode.SINGLE_COPY:
            text = texts[0] if texts else ''
            for index, media in enumerate(media_files, 1):
                output_name = OutputHandler.generate_filename(media, text, index, naming, timestamp)
                tasks.append(Task(media, text, style, position, output_name))

        elif mode == TaskMode.ONE_TO_ONE:
            count = min(len(texts), len(media_files))
            for i in range(count):
                output_name = OutputHandler.generate_filename(media_files[i], texts[i], i + 1, naming, timestamp)
                tasks.append(Task(media_files[i], texts[i], style, position, output_name))

        elif mode == TaskMode.RANDOM_MATCH:
            if not texts:
                return tasks
            shuffled_texts = []
            while len(shuffled_texts) < len(media_files):
                batch = texts.copy()
                random.shuffle(batch)
                shuffled_texts.extend(batch)
            for i in range(len(media_files)):
                output_name = OutputHandler.generate_filename(media_files[i], shuffled_texts[i], i + 1, naming, timestamp)
                tasks.append(Task(media_files[i], shuffled_texts[i], style, position, output_name))

        return tasks

    @staticmethod
    def execute_tasks(
        tasks: list[Task],
        output_dir: str,
        callback: Callable[[int, int, str], None] = None,
        task_callback: Callable[[Task, bool, str], None] = None
    ) -> list[str]:
        """执行任务"""
        results = []

        for idx, task in enumerate(tasks):
            output_file = None
            try:
                output_path = OutputHandler.create_output_directory(task.output_dir or output_dir)
                output_file = OutputHandler.reserve_output_path(output_path, task.output_name)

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

            except Exception as e:
                detail = OutputHandler.cleanup_failed_output(output_file, e)
                if task_callback:
                    task_callback(task, False, detail)
                if callback:
                    callback(idx + 1, len(tasks), f'失败: {task.output_name} - {detail}')
            else:
                results.append(str(output_file))
                if task_callback:
                    task_callback(task, True, str(output_file))
                if callback:
                    callback(idx + 1, len(tasks), f'已完成: {task.output_name}')

        return results
