import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from config.output_naming import NamingRule
from core.input_handler import InputHandler
from core.models import Task, TextStyle
from core.output_handler import OutputHandler
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT
from utils.file_utils import scan_folder


class TestIOResilience(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.style = TextStyle('', 16, (0, 0, 0))

    def tearDown(self):
        self.temporary.cleanup()

    def task(self, name):
        return Task('source.png', 'text', self.style, (0, 0), name)

    def test_custom_names_escape_windows_reserved_devices(self):
        for name in ('CONIN$', 'conout$', 'COM¹', 'LPT²', 'CON .detail'):
            with self.subTest(name=name):
                result = OutputHandler.generate_text_filename(1, '', NamingRule(True, name))
                self.assertEqual(result, '_' + name + '.png')

    def test_cleanup_failure_preserves_original_error_and_continues(self):
        original_unlink = Path.unlink

        def unlink(path, *args, **kwargs):
            if path.name == 'failed.png':
                raise PermissionError('share unavailable during cleanup')
            return original_unlink(path, *args, **kwargs)

        def save(image, path):
            if Path(path).name == 'failed.png':
                Path(path).write_bytes(b'partial')
                raise OSError('original encode error')
            image.save(path)

        for execute in (TaskManager.execute_tasks, TaskManagerMT.execute_tasks_parallel):
            with self.subTest(execute=execute.__name__):
                output = self.root / execute.__name__
                reports = []
                with patch.object(Path, 'unlink', unlink), \
                        patch('core.media_processor.ImageProcessor.draw_text_on_image',
                              side_effect=lambda *args: Image.new('RGB', (10, 10))), \
                        patch.object(OutputHandler, 'save_image', side_effect=save):
                    results = execute([self.task('failed.png'), self.task('ok.png')], str(output),
                                      task_callback=lambda *args: reports.append(args))
                self.assertEqual([Path(result).name for result in results], ['ok.png'])
                failure = next(detail for _, success, detail in reports if not success)
                self.assertIn('original encode error', failure)
                self.assertIn('share unavailable during cleanup', failure)
                self.assertIn('failed.png', failure)

    def test_owned_rendered_images_are_closed_after_success_and_failure(self):
        for execute in (TaskManager.execute_tasks, TaskManagerMT.execute_tasks_parallel):
            for fail in (False, True):
                with self.subTest(execute=execute.__name__, fail=fail):
                    image = Image.new('RGB', (10, 10))
                    with patch('core.media_processor.ImageProcessor.draw_text_on_image', return_value=image), \
                            patch.object(OutputHandler, 'save_image', side_effect=OSError('failed') if fail else None):
                        execute([self.task('output.png')], str(self.root / f'{execute.__name__}_{fail}'))
                    with self.assertRaises(ValueError):
                        image.getpixel((0, 0))

    def test_observer_failure_does_not_delete_successful_output(self):
        for execute in (TaskManager.execute_tasks, TaskManagerMT.execute_tasks_parallel):
            with self.subTest(execute=execute.__name__):
                output = self.root / execute.__name__
                observer = Mock(side_effect=RuntimeError('observer failed'))
                with patch('core.media_processor.ImageProcessor.draw_text_on_image',
                           side_effect=lambda *args: Image.new('RGB', (10, 10))):
                    with self.assertRaisesRegex(RuntimeError, 'observer failed'):
                        execute([self.task('good.png')], str(output), task_callback=observer)
                observer.assert_called_once()
                with Image.open(output / 'good.png') as image:
                    self.assertEqual(image.size, (10, 10))

    def test_recursive_scan_reports_access_error(self):
        def walk(path, onerror):
            onerror(PermissionError('unreadable child directory'))
            return iter(())

        with patch('utils.file_utils.os.walk', side_effect=walk):
            with self.assertRaisesRegex(PermissionError, 'unreadable child'):
                scan_folder(str(self.root), recursive=True)

    def test_corrupt_media_and_unwritable_directory_do_not_stop_other_tasks(self):
        corrupt = self.root / 'broken.png'
        corrupt.write_bytes(b'not an image')
        valid = self.root / 'source.png'
        Image.new('RGB', (30, 20), 'white').save(valid)
        blocked = self.root / 'blocked'
        blocked.write_bytes(b'not a directory')
        for execute in (TaskManager.execute_tasks, TaskManagerMT.execute_tasks_parallel):
            with self.subTest(execute=execute.__name__):
                output = self.root / execute.__name__
                tasks = [
                    Task(str(corrupt), 'text', self.style, (0, 0), 'corrupt.png'),
                    Task(str(valid), 'text', self.style, (0, 0), 'blocked.png',
                         output_dir=str(blocked)),
                    Task(str(valid), 'text', self.style, (0, 0), 'valid.png'),
                ]
                reports = []
                results = execute(tasks, str(output), task_callback=lambda *args: reports.append(args))
                self.assertEqual([Path(path).name for path in results], ['valid.png'])
                self.assertEqual(sum(not success for _, success, _ in reports), 2)
                self.assertEqual([path.name for path in output.iterdir()], ['valid.png'])
                self.assertEqual(blocked.read_bytes(), b'not a directory')

    def test_excel_workbook_closes_on_success_and_failure(self):
        for failure in (False, True):
            with self.subTest(failure=failure):
                workbook = Mock()
                workbook.active.max_row = 1
                with patch('core.input_handler.openpyxl.load_workbook', return_value=workbook), \
                        patch('core.input_handler.SheetImageLoader',
                              side_effect=OSError('broken workbook') if failure else None):
                    if failure:
                        with self.assertRaisesRegex(OSError, 'broken workbook'):
                            InputHandler.parse_excel_file('input.xlsx')
                    else:
                        self.assertEqual(InputHandler.parse_excel_file('input.xlsx'), [])
                workbook.close.assert_called_once()


if __name__ == '__main__':
    unittest.main()
