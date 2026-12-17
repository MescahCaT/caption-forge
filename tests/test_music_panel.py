import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PyQt5.QtCore import QSettings, Qt, QThreadPool
from PyQt5.QtWidgets import QApplication

from config.music_settings import MusicPreferences
from core.models import Task, TextStyle
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT
from ui.main_window import MainWindow
from ui.music_panel import MusicPanel


class TestMusicPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.preferences = MusicPreferences(QSettings(str(self.root / 'music.ini'), QSettings.IniFormat))
        self.panel = MusicPanel(preferences=self.preferences)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def test_import_deduplicates_preserves_order_reports_failure_and_removes(self):
        first, second, bad = (str(self.root / name) for name in ('one.wav', 'two.wav', 'bad.wav'))

        def validate(path):
            if path == bad:
                raise ValueError('broken music')
            return 1.2

        with patch('ui.music_panel.validate_audio_file', side_effect=validate) as validator, \
                patch('ui.music_panel.QMessageBox.warning') as warning:
            self.panel.add_files([first, second, first, bad])
        self.assertEqual(self.panel.music_files(), [first, second])
        self.assertEqual(validator.call_count, 3)
        self.assertIn('broken music', warning.call_args.args[2])
        self.panel.files.item(0).setSelected(True)
        self.panel.remove_selected()
        self.assertEqual(self.panel.music_files(), [second])
        self.assertTrue(self.panel.files.item(0).text().startswith('1. '))
        self.panel.clear_files()
        self.assertEqual(self.panel.music_files(), [])
        self.assertIn('0 首', self.panel.summary.text())

    def test_volume_mode_enable_persist_but_music_list_does_not(self):
        self.panel.enabled.setChecked(True)
        self.panel.original_volume.setValue(70)
        self.panel.music_volume.setValue(35)
        self.panel.mode.setCurrentIndex(1)
        with patch('ui.music_panel.validate_audio_file', return_value=1):
            self.panel.add_files([str(self.root / 'one.wav')])
        restored = MusicPanel(preferences=self.preferences)
        try:
            self.assertTrue(restored.enabled.isChecked())
            self.assertEqual(restored.original_volume.value(), 70)
            self.assertEqual(restored.music_volume.value(), 35)
            self.assertEqual(restored.mode.currentData(), 'random')
            self.assertEqual(restored.music_files(), [])
        finally:
            restored.close()
            restored.deleteLater()


class TestMusicTaskIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.preferences = MusicPreferences(QSettings(str(self.root / 'music.ini'), QSettings.IniFormat))
        with patch('ui.music_panel.MusicPreferences', return_value=self.preferences):
            self.window = MainWindow()
        self.window.text_input.setPlainText('caption')
        self.picture = str(self.root / 'picture.png')
        Image.new('RGB', (120, 90)).save(self.picture)
        self.media = [self.picture, str(self.root / 'first.mp4'), str(self.root / 'second.mp4')]
        self.window.media_files = self.media.copy()
        for path in self.media:
            self.window.file_list.add_media(path)
        self.window.output_dir = str(self.root / 'output')
        self.music = [str(self.root / 'one.wav'), str(self.root / 'two.wav')]
        with patch('ui.music_panel.validate_audio_file', return_value=1):
            self.window.music_panel.add_files(self.music)

    def tearDown(self):
        self.window.set_running(False)
        self.window.close()
        QThreadPool.globalInstance().waitForDone(5000)
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def capture_tasks(self):
        with patch('ui.main_window.TaskWorker') as worker:
            self.window.start_task()
            tasks = worker.call_args.args[0]
        self.window.set_running(False)
        return tasks

    def test_pure_text_and_running_disable_music_without_losing_parameters(self):
        panel = self.window.music_panel
        panel.enabled.setChecked(True)
        panel.music_volume.setValue(43)
        self.window.output_mode_combo.setCurrentIndex(1)
        self.assertFalse(panel.isEnabled())
        self.window.set_running(True)
        self.window.set_running(False)
        self.assertFalse(panel.isEnabled())
        self.window.output_mode_combo.setCurrentIndex(0)
        self.assertTrue(panel.isEnabled())
        self.window.set_running(True)
        self.assertFalse(panel.isEnabled())
        self.window.set_running(False)
        self.assertTrue(panel.isEnabled())
        self.assertEqual(panel.music_volume.value(), 43)

    def test_selected_video_mapping_survives_completed_reordering_and_volume_change(self):
        window = self.window
        window.music_panel.enabled.setChecked(True)
        window.file_list.set_result(2, True, 'saved.mp4')
        window.file_list.clearSelection()
        for row in range(window.file_list.count()):
            item = window.file_list.item(row)
            item.setSelected(item.data(Qt.UserRole) == 2)
        window.scope_combo.setCurrentIndex(1)
        first = self.capture_tasks()
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0].media_path, self.media[2])
        self.assertEqual(first[0].music_path, self.music[1])
        window.music_panel.music_volume.setValue(47)
        second = self.capture_tasks()
        self.assertEqual(second[0].music_path, self.music[1])
        self.assertEqual(second[0].music_volume, 0.47)
        window.music_panel.enabled.setChecked(False)
        self.assertIsNone(self.capture_tasks()[0].music_path)

    def test_images_do_not_require_music_and_missing_music_blocks_video(self):
        window = self.window
        window.music_panel.enabled.setChecked(True)
        window.music_panel.clear_files()
        window.file_list.clearSelection()
        window.file_list.item(0).setSelected(True)
        window.scope_combo.setCurrentIndex(1)
        self.assertEqual(self.capture_tasks()[0].media_path, self.picture)
        window.scope_combo.setCurrentIndex(0)
        with patch('ui.main_window.TaskWorker') as worker, \
                patch('ui.main_window.QMessageBox.warning') as warning:
            window.start_task()
        worker.assert_not_called()
        warning.assert_called_once()

    def test_both_managers_pass_task_audio_settings_to_video_processor(self):
        task = Task(self.media[1], 'caption', TextStyle('', 16, (255, 255, 255)),
                    (0, 0), 'video.mp4', music_path=self.music[0],
                    original_volume=0.6, music_volume=0.3)
        for execute, label in ((TaskManager.execute_tasks, 'serial'),
                               (TaskManagerMT.execute_tasks_parallel, 'parallel')):
            with self.subTest(manager=label), \
                    patch('core.media_processor.VideoProcessor.add_text_to_video') as encode:
                results = execute([task], str(self.root / label))
            self.assertEqual(len(results), 1)
            self.assertEqual(encode.call_args.kwargs,
                             {'music_path': self.music[0], 'original_volume': 0.6, 'music_volume': 0.3})


if __name__ == '__main__':
    unittest.main()
