import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PyQt5.QtCore import QSettings, Qt, QThreadPool
from PyQt5.QtWidgets import QApplication

from config.output_naming import NamingPreferences, NamingRule
from config.style_presets import StylePresets
from core.input_handler import InputHandler
from core.models import TaskMode, TextStyle
from core.output_handler import OutputHandler
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT
from ui.main_window import MainWindow
from ui.naming_dialog import NamingDialog


class TestNaming(unittest.TestCase):
    def test_default_names_are_unchanged(self):
        rule = NamingRule()
        self.assertEqual(OutputHandler.generate_filename('素材.avi', '文 案', naming=rule), '素材_文案.mp4')
        self.assertEqual(OutputHandler.generate_text_filename(2, '文 案', rule), 'text_002_文案.png')

    def test_components_lengths_start_width_date_and_extensions(self):
        rule = NamingRule(True, '{prefix}{date}_{index}_{name}_{text}{suffix}',
                          '前-', '-后', 2, 3, 7, 3, '%Y-%m-%d')
        date = datetime(2026, 12, 15)
        self.assertEqual(OutputHandler.generate_filename('素材名称.mov', '文 案示例', 2, rule, date),
                         '前-2026-12-15_008_素材_文案示-后.mp4')
        rule.template = '{index}'
        rule.index_width = 0
        self.assertEqual(OutputHandler.generate_text_filename(2, '文案', rule, date), '8.png')
        rule.template = '{name}{text}'
        rule.name_length = 0
        self.assertEqual(OutputHandler.generate_filename('name.jpg', 'text', naming=rule), 'tex.jpg')
        rule.name_length = 2
        rule.text_length = 0
        self.assertEqual(OutputHandler.generate_filename('name.jpg', 'text', naming=rule), 'na.jpg')

    def test_invalid_templates_and_unsafe_names(self):
        for template in ('', '{unknown}', '{name[0]}', '{index:03d}', '{name!r}', '{name'):
            with self.subTest(template=template), self.assertRaises(ValueError):
                OutputHandler.generate_text_filename(1, '文案', NamingRule(True, template))
        rule = NamingRule(True, '{prefix}', prefix='../folder/CON:*?')
        name = OutputHandler.generate_text_filename(1, '文案', rule)
        self.assertEqual(Path(name).name, name)
        self.assertFalse(any(char in name for char in '<>:"/\\|?*'))
        self.assertEqual(OutputHandler.generate_text_filename(1, '', NamingRule(True, 'CON')), '_CON.png')
        with self.assertRaises(ValueError):
            OutputHandler.generate_text_filename(1, '', NamingRule(True, '{text}'))
        long_name = OutputHandler.generate_text_filename(1, '', NamingRule(True, '😀' * 300))
        self.assertLessEqual(len(Path(long_name).stem.encode('utf-16-le')), 400)

    def test_task_factories_apply_numbering_in_all_modes(self):
        rule = NamingRule(True, '{index}', start_index=10)
        style = TextStyle('', 16, (0, 0, 0))
        for mode in TaskMode:
            tasks = TaskManager.create_tasks(['a', 'b'], ['a.png', 'b.png'], mode, style, (0, 0), rule)
            self.assertEqual([task.output_name for task in tasks], ['10.png', '11.png'])
            tasks = TaskManager.create_text_tasks(['a', 'b'], (120, 100), (255, 255, 255),
                                                  style, (0, 0), mode, naming=rule)
            self.assertEqual([task.output_name for task in tasks], ['10.png', '11.png'])


class TestFolderRouting(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.sources = []
        for relative in ('first/a.png', 'second/deep/b.png', 'second/输出作品/skip.png'):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            Image.new('RGB', (80, 60), (40, 50, 60)).save(path)
            self.sources.append(path)
        (self.root / 'folder.png').mkdir()
        self.style = TextStyle('', 16, (255, 255, 255))

    def tearDown(self):
        self.directory.cleanup()

    def test_recursive_fallback_prunes_outputs_and_handles_deep_video(self):
        video = self.root / 'first/deeper/clip.MOV'
        video.parent.mkdir()
        video.write_bytes(b'')
        files, recursive = InputHandler.parse_folder_with_mode(str(self.root))
        self.assertTrue(recursive)
        self.assertEqual(set(files), {str(self.sources[0]), str(self.sources[1]), str(video)})
        self.assertEqual(InputHandler.parse_folder(str(self.root)), files)

    def test_direct_media_disables_recursive_fallback(self):
        direct = self.root / 'direct.png'
        Image.new('RGB', (80, 60)).save(direct)
        self.assertEqual(InputHandler.parse_folder_with_mode(str(self.root)), ([str(direct)], False))

    def test_empty_folder_and_invalid_folder(self):
        empty = self.root / 'empty'
        empty.mkdir()
        self.assertEqual(InputHandler.parse_folder_with_mode(str(empty)), ([], True))
        with self.assertRaises(ValueError):
            InputHandler.parse_folder_with_mode(str(self.sources[0]))

    def test_serial_parallel_route_each_task_and_preserve_existing_files(self):
        for parallel in (False, True):
            tasks = TaskManager.create_tasks(['文案'], [str(path) for path in self.sources[:2]],
                                             TaskMode.SINGLE_COPY, self.style, (2, 2))
            for task in tasks:
                task.output_dir = str(Path(task.media_path).parent / '输出作品')
            fallback = self.root / 'unused'
            execute = TaskManagerMT.execute_tasks_parallel if parallel else TaskManager.execute_tasks
            first = execute(tasks, str(fallback))
            snapshot = {name: Path(name).read_bytes() for name in first}
            second = execute(tasks, str(fallback))
            self.assertEqual(len(set(first + second)), 4)
            self.assertFalse(fallback.exists())
            self.assertEqual(snapshot, {name: Path(name).read_bytes() for name in first})
            self.assertEqual({Path(name).parent for name in first},
                             {path.parent / '输出作品' for path in self.sources[:2]})
            files, _ = InputHandler.parse_folder_with_mode(str(self.root))
            self.assertEqual(set(files), {str(path) for path in self.sources[:2]})


class TestNamingUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.preferences = NamingPreferences(QSettings(str(self.root / 'naming.ini'), QSettings.IniFormat))
        self.styles = StylePresets(QSettings(str(self.root / 'styles.ini'), QSettings.IniFormat))
        with patch('ui.main_window.NamingPreferences', return_value=self.preferences), \
                patch('ui.preview_editor.StylePresets', return_value=self.styles):
            self.window = MainWindow()
        self.sources = []
        for relative in ('first/a.png', 'second/deep/b.png'):
            path = self.root / relative
            path.parent.mkdir(parents=True)
            Image.new('RGB', (80, 60), (40, 50, 60)).save(path)
            self.sources.append(path)

    def tearDown(self):
        self.window.set_running(False)
        self.window.file_list.clear()
        QThreadPool.globalInstance().waitForDone(3000)
        self.app.processEvents()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def capture_tasks(self):
        with patch('ui.main_window.TaskWorker') as worker:
            self.window.start_task()
            tasks = worker.call_args.args[0]
        self.window.set_running(False)
        return tasks

    def test_dialog_preview_persistence_and_invalid_template(self):
        dialog = NamingDialog(NamingRule(), self.preferences, 'sample.mov', '示例文案')
        dialog.enabled.setChecked(True)
        dialog.template.setCurrentText('{prefix}{index}{suffix}')
        dialog.fields['prefix'].setText('前')
        dialog.fields['suffix'].setText('后')
        dialog.fields['start_index'].setValue(8)
        self.assertEqual(dialog.preview.text(), '文件名预览：前8后.mp4')
        dialog.accept()
        self.assertEqual(self.preferences.load(), dialog.rule)
        dialog.template.setCurrentText('{unknown}')
        self.assertIn('模板无效', dialog.preview.text())
        with patch('ui.naming_dialog.QMessageBox.warning') as warning:
            dialog.accept()
        warning.assert_called_once()
        self.assertEqual(self.preferences.load().template, '{prefix}{index}{suffix}')
        dialog.deleteLater()

    def test_mixed_import_routing_selected_numbering_and_clear(self):
        window = self.window
        window.add_folder_path(str(self.root))
        window.process_dropped_file(str(self.sources[0]))
        window.set_loaded_texts(['first', 'second', 'third'])
        window.mode_combo.setCurrentIndex(1)
        window.naming_rule = NamingRule(True, '{index}', start_index=5)
        window.scope_combo.setCurrentIndex(1)
        window.file_list.clearSelection()
        for row in (1, 2):
            window.file_list.item(row).setSelected(True)
        tasks = self.capture_tasks()
        self.assertEqual([task.output_name for task in tasks], ['5.png', '6.png'])
        self.assertEqual([task.text for task in tasks], ['second', 'third'])
        self.assertEqual(tasks[0].output_dir, str(self.sources[1].parent / '输出作品'))
        self.assertIsNone(tasks[1].output_dir)
        self.assertEqual(set(window.active_output_dirs), {tasks[0].output_dir, window.output_dir})
        with patch('ui.main_window.QMessageBox.information') as information:
            window.on_finished([])
        self.assertIn(tasks[0].output_dir, information.call_args.args[2])
        window.clear_files()
        self.assertEqual(window.media_output_dirs, {})
        self.assertTrue(window.folder_mode_label.isHidden())

    def test_pure_text_ignores_media_routing_and_remaining_numbers_restart(self):
        window = self.window
        window.add_folder_path(str(self.root))
        window.set_loaded_texts(['first', 'second'])
        window.naming_rule = NamingRule(True, '{index}', start_index=10)
        window.file_list.set_result(0, True, 'saved.png')
        window.scope_combo.setCurrentIndex(2)
        tasks = self.capture_tasks()
        self.assertEqual([task.output_name for task in tasks], ['10.png'])
        window.output_mode_combo.setCurrentIndex(1)
        tasks = self.capture_tasks()
        self.assertEqual([task.output_name for task in tasks], ['10.png', '11.png'])
        self.assertTrue(all(task.output_dir is None for task in tasks))
        self.assertTrue(window.folder_mode_label.isHidden())


if __name__ == '__main__':
    unittest.main()
