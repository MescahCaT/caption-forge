import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
from PIL import Image
from PyQt5.QtCore import QSettings, Qt, QThreadPool
from PyQt5.QtWidgets import QApplication
from moviepy import AudioClip, ColorClip, VideoFileClip

from config.music_settings import MusicPreferences
from config.output_naming import NamingPreferences
from config.style_presets import StylePresets
from ui.main_window import MainWindow


class TestMusicOptionalText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

        def settings(name):
            return QSettings(str(self.root / name), QSettings.IniFormat)

        with patch('ui.music_panel.MusicPreferences', return_value=MusicPreferences(settings('music.ini'))), \
                patch('ui.main_window.NamingPreferences', return_value=NamingPreferences(settings('naming.ini'))), \
                patch('ui.preview_editor.StylePresets', return_value=StylePresets(settings('styles.ini'))):
            self.window = MainWindow()
        picture = self.root / 'picture.png'
        Image.new('RGB', (120, 90), (20, 40, 60)).save(picture)
        self.media = [str(picture), str(self.root / 'first.mp4'), str(self.root / 'second.mp4')]
        self.set_media(self.media)
        self.music = [str(self.root / 'one.wav'), str(self.root / 'two.wav')]
        with patch('ui.music_panel.validate_audio_file', return_value=1):
            self.window.music_panel.add_files(self.music)
        self.window.music_panel.enabled.setChecked(True)
        self.window.output_dir = str(self.root / 'output')

    def tearDown(self):
        worker = getattr(self.window, 'worker', None)
        if worker is not None and hasattr(worker, 'wait'):
            worker.wait(10000)
        self.window.set_running(False)
        self.window.close()
        QThreadPool.globalInstance().waitForDone(5000)
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def set_media(self, paths):
        self.window.media_files = list(paths)
        self.window.file_list.clear()
        for path in paths:
            self.window.file_list.add_media(path)

    def capture_tasks(self):
        with patch('ui.main_window.TaskWorker') as worker, \
                patch('ui.main_window.QMessageBox.warning') as warning:
            self.window.start_task()
            warning.assert_not_called()
            self.assertIsNotNone(worker.call_args)
            tasks = worker.call_args.args[0]
        self.window.set_running(False)
        return tasks

    def assert_blocked(self):
        self.assertFalse(self.window.check_input_validation())
        with patch('ui.main_window.TaskWorker') as worker, \
                patch('ui.main_window.QMessageBox.warning') as warning:
            self.window.start_task()
        worker.assert_not_called()
        warning.assert_called_once()

    def test_empty_text_exports_videos_in_every_caption_mode_and_skips_images(self):
        for mode in range(3):
            with self.subTest(mode=mode):
                self.window.mode_combo.setCurrentIndex(mode)
                self.assertTrue(self.window.check_input_validation())
                tasks = self.capture_tasks()
                self.assertEqual([task.media_path for task in tasks], self.media[1:])
                self.assertEqual([task.text for task in tasks], ['', ''])
                self.assertEqual([task.music_path for task in tasks], self.music)
                self.window.check_input_validation()
                self.assertIn('待处理 2', self.window.task_summary.text())

    def test_selected_and_remaining_keep_original_music_mapping_after_reordering(self):
        window = self.window
        window.mode_combo.setCurrentIndex(1)
        window.file_list.set_result(2, True, 'saved.mp4')
        window.file_list.clearSelection()
        for row in range(window.file_list.count()):
            item = window.file_list.item(row)
            item.setSelected(item.data(Qt.UserRole) == 2)
        window.scope_combo.setCurrentIndex(1)
        selected = self.capture_tasks()
        self.assertEqual([(task.media_path, task.music_path) for task in selected],
                         [(self.media[2], self.music[1])])
        window.scope_combo.setCurrentIndex(2)
        remaining = self.capture_tasks()
        self.assertEqual([(task.media_path, task.music_path) for task in remaining],
                         [(self.media[1], self.music[0])])

    def test_music_changes_refresh_validation_without_text_edits(self):
        window = self.window
        self.assertTrue(window.check_input_validation())
        window.music_panel.enabled.setChecked(False)
        self.assertTrue(window.warning_label.text())
        window.music_panel.enabled.setChecked(True)
        self.assertIn('待处理 2', window.task_summary.text())
        window.music_panel.clear_files()
        self.assertTrue(window.warning_label.text())
        self.assertFalse(window.check_input_validation())

    def test_missing_disabled_music_and_pure_text_still_require_text(self):
        window = self.window
        for condition in ('disabled', 'empty', 'pure_text'):
            with self.subTest(condition=condition):
                window.music_panel.enabled.setChecked(condition != 'disabled')
                if condition == 'empty':
                    window.music_panel.clear_files()
                if condition == 'pure_text':
                    with patch('ui.music_panel.validate_audio_file', return_value=1):
                        window.music_panel.add_files(self.music)
                    window.output_mode_combo.setCurrentIndex(1)
                self.assert_blocked()

    def test_image_only_selection_does_not_create_empty_caption_copy(self):
        window = self.window
        window.file_list.clearSelection()
        window.file_list.item(0).setSelected(True)
        window.scope_combo.setCurrentIndex(1)
        self.assert_blocked()

    def test_existing_text_retains_one_to_one_caption_count(self):
        window = self.window
        window.set_loaded_texts(['first caption'])
        window.mode_combo.setCurrentIndex(1)
        tasks = self.capture_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].media_path, self.media[0])
        self.assertEqual(tasks[0].text, 'first caption')
        self.assertIsNone(tasks[0].music_path)

    def test_real_window_worker_exports_video_with_music_and_no_caption(self):
        source, music = self.root / '实际视频.mp4', self.root / '短音乐.wav'
        with ColorClip((160, 96), (20, 50, 90), duration=0.4) as clip:
            clip.write_videofile(str(source), fps=10, codec='libx264', audio=False, logger=None)
        with AudioClip(lambda t: 0.2 * np.sin(2 * np.pi * 880 * np.asarray(t)),
                       duration=0.15, fps=44100) as audio:
            audio.write_audiofile(str(music), codec='pcm_s16le', logger=None)
        self.set_media([str(source)])
        self.window.music_panel.clear_files()
        self.window.music_panel.add_files([str(music)])
        self.window.music_panel.music_volume.setValue(50)
        self.window.mode_combo.setCurrentIndex(2)
        with patch.object(self.window, 'show_completion') as completion:
            self.window.start_task()
            deadline = time.monotonic() + 15
            while self.window.running and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
            self.window.worker.wait(10000)
            self.app.processEvents()
        self.assertFalse(self.window.running)
        self.assertEqual(self.window.run_successes, 1)
        self.assertEqual(self.window.run_failures, [])
        self.assertEqual(self.window.worker.tasks[0].text, '')
        self.assertEqual(len(self.window.worker.results), 1)
        completion.assert_called_once()
        with VideoFileClip(self.window.worker.results[0]) as result:
            self.assertAlmostEqual(result.duration, 0.4, delta=0.06)
            self.assertIsNotNone(result.audio)
            samples = np.concatenate(list(result.audio.iter_chunks(chunksize=1024, logger=None)))
            self.assertGreater(float(np.sqrt(np.mean(samples ** 2))), 0.02)
            np.testing.assert_allclose(result.get_frame(0.2)[30, 30], (20, 50, 90), atol=5)


if __name__ == '__main__':
    unittest.main()
