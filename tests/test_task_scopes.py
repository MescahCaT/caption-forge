import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PyQt5.QtCore import QSettings, Qt, QThreadPool
from PyQt5.QtWidgets import QApplication
from config.style_presets import StylePresets
from core.models import TaskMode, TextStyle
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT
from ui.main_window import MainWindow, TaskWorker
from utils.validator import validate_task_count


class TestTaskScopes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        settings = QSettings(str(self.root / 'styles.ini'), QSettings.IniFormat)
        with patch('ui.preview_editor.StylePresets', return_value=StylePresets(settings)):
            self.window = MainWindow()
        for index in range(3):
            path = self.root / f'photo{index}.png'
            Image.new('RGB', (160, 120), (index, 30, 40)).save(path)
            self.window.process_dropped_file(str(path))
        self.window.set_loaded_texts(['first', 'second', 'third'])
        self.window.update_preview()

    def tearDown(self):
        self.window.set_running(False)
        self.window.file_list.clear()
        QThreadPool.globalInstance().waitForDone(3000)
        self.app.processEvents()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def test_random_reuses_captions_and_covers_every_media(self):
        style = TextStyle('', 24, (0, 0, 0))
        tasks = TaskManager.create_tasks(['one', 'two'], ['a.png', 'b.png', 'c.png', 'd.png', 'e.png'],
                                         TaskMode.RANDOM_MATCH, style, (10, 10))
        self.assertEqual(len(tasks), 5)
        self.assertEqual({task.text for task in tasks[:2]}, {'one', 'two'})
        self.assertTrue(all(task.text in ('one', 'two') for task in tasks))
        self.assertEqual(validate_task_count(2, 5, 'random_match'), (True, ''))
        self.assertFalse(validate_task_count(0, 5, 'random_match')[0])

    def test_selected_one_to_one_keeps_original_mapping_after_completed_reorder(self):
        window = self.window
        window.mode_combo.setCurrentIndex(1)
        window.file_list.set_result(2, True, 'saved.png')
        self.assertEqual(window.file_list.item(0).data(Qt.UserRole), 2)
        window.file_list.clearSelection()
        window.file_list.item(0).setSelected(True)
        window.scope_combo.setCurrentIndex(1)
        with patch('ui.main_window.TaskWorker') as worker:
            window.start_task()
            tasks = worker.call_args.args[0]
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].media_path, window.media_files[2])
        self.assertEqual(tasks[0].text, 'third')
        window.set_running(False)
        window.file_list.setCurrentRow(0)
        window.update_preview()
        self.assertEqual(window.preview_editor.current_text, 'third')

    def test_remaining_includes_failures_and_completion_mark_is_session_state(self):
        media = self.window.file_list
        media.set_result(1, True, 'output.png')
        media.set_result(2, False, 'cannot read source')
        self.window.scope_combo.setCurrentIndex(2)
        self.assertEqual(self.window.target_indices(), [0, 2])
        self.assertIn('已完成', media.item(0).text())
        failed = next(media.item(i) for i in range(media.count())
                      if media.item(i).data(Qt.UserRole) == 2)
        self.assertIn('cannot read source', failed.toolTip())
        self.window.preview_editor.size_slider.setValue(60)
        self.assertEqual(self.window.target_indices(), [0, 2])
        self.window.scope_combo.setCurrentIndex(0)
        self.assertEqual(self.window.target_indices(), [0, 1, 2])

    def test_managers_emit_structured_success_and_failure(self):
        style = TextStyle('', 24, (0, 0, 0))
        tasks = TaskManager.create_tasks(['text'], [self.window.media_files[0], 'unsupported.xyz'],
                                         TaskMode.SINGLE_COPY, style, (10, 10))
        for parallel in (False, True):
            callbacks = []
            output = str(self.root / ('parallel' if parallel else 'serial'))
            if parallel:
                results = TaskManagerMT.execute_tasks_parallel(
                    tasks, output, task_callback=lambda *args: callbacks.append(args))
            else:
                results = TaskManager.execute_tasks(
                    tasks, output, task_callback=lambda *args: callbacks.append(args))
            self.assertEqual(len(results), 1)
            self.assertTrue(Path(results[0]).is_file())
            self.assertEqual({(id(task), success) for task, success, _ in callbacks},
                             {(id(tasks[0]), True), (id(tasks[1]), False)})

    def test_worker_top_level_failure_finishes_and_running_guard_blocks_edits(self):
        worker = TaskWorker([], str(self.root / 'out'))
        failures = []
        worker.failed.connect(failures.append)
        with patch('ui.main_window.TaskManager.execute_tasks', side_effect=OSError('bad directory')):
            worker.run()
        self.assertEqual(failures, ['bad directory'])
        self.assertEqual(worker.results, [])
        self.window.set_running(True)
        before = list(self.window.media_files)
        self.window.process_dropped_file('new.png')
        self.assertEqual(self.window.media_files, before)
        with patch('ui.main_window.TaskWorker') as create:
            self.window.start_task()
        create.assert_not_called()
        self.assertFalse(self.window.scope_combo.isEnabled())

    def test_completion_reports_success_failure_and_actual_outputs(self):
        window = self.window
        tasks = TaskManager.create_tasks(
            ['text'], [window.media_files[0]] * 2 + ['unsupported.xyz'],
            TaskMode.SINGLE_COPY, window.preview_editor.current_style, (2, 2))
        window.active_task_indices = {id(task): index for index, task in enumerate(tasks)}
        window.run_successes = 0
        results = TaskManagerMT.execute_tasks_parallel(
            tasks, str(self.root / 'summary'), task_callback=window.on_task_finished)
        with patch.object(window, 'show_completion') as information:
            window.on_finished(results)
        self.assertIn('成功 2 · 失败 1 · 输出 2 个', window.task_summary.text())
        self.assertIn('实际输出文件数: 2', information.call_args.args[0])
        self.assertIn('不支持的素材格式', information.call_args.args[1])

    def test_real_worker_failure_details_survive_selection_and_refresh(self):
        window = self.window
        window.output_dir = str(self.root / 'worker-output')
        window.use_multithread = True
        failure = OSError(1455, '页面文件太小，无法完成操作')
        with patch('core.task_manager_mt.TaskManagerMT._write_task', side_effect=failure), \
                patch.object(window, 'show_completion') as completion:
            window.start_task()
            deadline = time.monotonic() + 5
            while window.running and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            window.worker.wait(5000)
            self.app.processEvents()
        self.assertFalse(window.running)
        self.assertEqual(len(window.run_failures), 3)
        for row in range(window.file_list.count()):
            item = window.file_list.item(row)
            self.assertEqual(item.data(Qt.UserRole + 1), 'failed')
            detail = item.data(window.file_list.DETAIL_ROLE)
            self.assertIn('1455', detail)
            self.assertIn('页面文件太小', detail)
            self.assertIn(item.data(window.file_list.SOURCE_ROLE), item.toolTip())
            self.assertIn(detail, item.toolTip())
            window.file_list.setCurrentRow(row)
            window.update_preview()
            window.preview_editor.refresh_preview()
            window.check_input_validation()
            self.assertEqual(item.data(window.file_list.DETAIL_ROLE), detail)
            self.assertIn(detail, item.toolTip())
        self.assertIn('页面文件太小', completion.call_args.args[0])
        self.assertIn('1455', completion.call_args.args[1])

    def test_empty_exception_message_has_type_in_both_managers(self):
        tasks = TaskManager.create_tasks(['text'], [self.window.media_files[0]],
                                         TaskMode.SINGLE_COPY, self.window.preview_editor.current_style, (0, 0))
        for manager, name in ((TaskManager.execute_tasks, 'serial'),
                              (TaskManagerMT.execute_tasks_parallel, 'parallel')):
            failures = []
            with patch('core.media_processor.ImageProcessor.draw_text_on_image', side_effect=MemoryError()):
                manager(tasks, str(self.root / name), task_callback=lambda *args: failures.append(args))
            self.assertEqual(failures[0][2], 'MemoryError')


if __name__ == '__main__':
    unittest.main()
