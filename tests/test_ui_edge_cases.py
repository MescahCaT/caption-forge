import os
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PyQt5.QtCore import QSettings, Qt, QThreadPool
from PyQt5.QtGui import QCloseEvent
from PyQt5.QtWidgets import QApplication

from config.output_naming import NamingPreferences, NamingRule
from config.style_presets import StylePresets
from ui.main_window import MainWindow, TaskWorker


class TestUIEdgeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.preferences = NamingPreferences(QSettings(str(self.root / 'naming.ini'), QSettings.IniFormat))
        styles = StylePresets(QSettings(str(self.root / 'styles.ini'), QSettings.IniFormat))
        with patch('ui.main_window.NamingPreferences', return_value=self.preferences), \
                patch('ui.preview_editor.StylePresets', return_value=styles):
            self.window = MainWindow()
        for index in range(3):
            path = self.root / f'{index}.png'
            Image.new('RGB', (100, 80), 'white').save(path)
            self.window.process_dropped_file(str(path))

    def tearDown(self):
        self.window.set_running(False)
        self.window.file_list.clear()
        QThreadPool.globalInstance().waitForDone(3000)
        self.app.processEvents()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def test_clearing_one_caption_preserves_batch_and_export_mapping(self):
        window = self.window
        window.set_loaded_texts(['first', 'second', 'third'])
        window.mode_combo.setCurrentIndex(1)
        window.file_list.setCurrentRow(1)
        window.text_input.clear()
        self.assertEqual(window.texts, ['first', '', 'third'])
        window.file_list.setCurrentRow(2)
        self.assertEqual(window.preview_editor.current_text, 'third')
        window.naming_rule = NamingRule(True, '{index}', start_index=7)
        window.output_dir = str(self.root / 'out')
        with patch.object(window, 'show_completion'):
            window.start_task()
            deadline = time.monotonic() + 5
            while window.running and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            window.worker.wait(5000)
            self.app.processEvents()
        self.assertFalse(window.running)
        self.assertEqual(window.run_successes, 3)
        self.assertEqual({path.name for path in (self.root / 'out').iterdir()}, {'7.png', '8.png', '9.png'})

    def test_failed_txt_and_folder_import_preserve_existing_inputs(self):
        window = self.window
        window.set_loaded_texts(['first', 'second'])
        before = list(window.media_files)
        invalid = self.root / 'invalid.txt'
        invalid.write_bytes(b'\xff\xfe\xff')
        with patch('ui.main_window.QMessageBox.warning') as warning:
            window.process_dropped_file(str(invalid))
        warning.assert_called_once()
        self.assertEqual(window.texts, ['first', 'second'])
        with patch('ui.main_window.InputHandler.parse_folder_with_mode', side_effect=PermissionError('denied')), \
                patch('ui.main_window.QMessageBox.warning') as warning:
            window.add_folder_path(str(self.root))
        warning.assert_called_once()
        self.assertEqual(window.media_files, before)
        self.assertEqual(window.media_output_dirs, {})

    def test_selected_one_to_one_summary_counts_only_mapped_tasks(self):
        window = self.window
        window.set_loaded_texts(['first'])
        window.mode_combo.setCurrentIndex(1)
        self.assertTrue(window.check_input_validation())
        self.assertIn('待处理 1', window.task_summary.text())
        self.assertIn('生成1个文件', window.warning_label.text())
        window.scope_combo.setCurrentIndex(1)
        window.file_list.clearSelection()
        window.file_list.item(2).setSelected(True)
        self.assertFalse(window.check_input_validation())
        self.assertIn('待处理 0', window.task_summary.text())
        self.assertIn('没有对应文案', window.warning_label.text())

    def test_text_canvas_status_resets_after_text_fits(self):
        editor = self.window.preview_editor
        editor.load_text_canvas((120, 120), (255, 255, 255), 'W' * 80, editor.current_style)
        self.assertIn('超出画布', editor.preview_info.text())
        editor.current_text = 'a'
        editor.render_text_preview()
        self.assertNotIn('超出画布', editor.preview_info.text())
        self.assertNotIn('自动适配', editor.preview_info.text())
        self.assertIn('120 × 120', editor.preview_info.text())

    def test_worker_results_do_not_unlock_window_before_thread_returns(self):
        window = self.window
        window.set_loaded_texts(['caption'])
        for failure in (False, True):
            with self.subTest(failure=failure):
                results_ready, release = Event(), Event()

                class PausedWorker(TaskWorker):
                    def run(self):
                        super().run()
                        results_ready.set()
                        release.wait(5)

                with patch('ui.main_window.TaskWorker', PausedWorker), \
                        patch('ui.main_window.TaskManager.execute_tasks',
                              side_effect=OSError('worker failed') if failure else None,
                              return_value=['saved.png']), \
                        patch('ui.main_window.QMessageBox.information'), \
                        patch.object(window, 'show_completion') as completed:
                    try:
                        window.start_task()
                        worker = window.worker
                        self.assertTrue(results_ready.wait(3))
                        self.app.processEvents()
                        self.assertTrue(window.running)
                        self.assertTrue(worker.isRunning())
                        self.assertFalse(window.btn_start.isEnabled())
                        self.assertEqual(worker.results, [] if failure else ['saved.png'])
                        if failure:
                            self.assertEqual(window.run_error, 'worker failed')
                        window.start_task()
                        self.assertIs(window.worker, worker)
                        close = QCloseEvent()
                        window.closeEvent(close)
                        self.assertFalse(close.isAccepted())
                        completed.assert_not_called()
                    finally:
                        release.set()
                        window.worker.wait(5000)
                        self.app.processEvents()
                    self.assertFalse(window.running)
                    self.assertFalse(worker.isRunning())
                    self.assertTrue(window.btn_start.isEnabled())
                    completed.assert_called_once()


if __name__ == '__main__':
    unittest.main()
