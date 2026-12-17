import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from core.models import TaskMode, TextStyle
from core.output_handler import OutputHandler
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT
from utils.file_utils import is_network_path


class TestNetworkOutput(unittest.TestCase):
    def test_unc_and_mapped_drive_detection(self):
        for path in (r'\\server\share\out.png', '//server/share/out.png',
                     r'\\?\UNC\server\share\out.png'):
            self.assertTrue(is_network_path(path))
        if os.name == 'nt':
            with patch('utils.file_utils._is_remote_drive', return_value=True) as drive:
                self.assertTrue(is_network_path(r'Z:\out.png'))
                drive.assert_called_with('Z:\\')
            with patch('utils.file_utils._is_remote_drive', return_value=False):
                self.assertFalse(is_network_path(r'C:\out.png'))
                self.assertFalse(is_network_path(r'\\?\C:\out.png'))

    def test_network_formats_match_local_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = Image.new('RGB', (43, 31), (30, 100, 170))
            for extension in ('.png', '.jpg', '.jpeg', '.bmp', '.webp'):
                with self.subTest(extension=extension):
                    local, network = root / ('local' + extension), root / ('network' + extension)
                    OutputHandler.save_image(image, str(local))
                    with patch('core.output_handler.is_network_path', return_value=True):
                        OutputHandler.save_image(image, str(network))
                    self.assertEqual(local.read_bytes(), network.read_bytes())
                    with Image.open(network) as loaded:
                        self.assertEqual(loaded.size, image.size)

    def test_copy_is_serial_and_encoding_runs_before_copy(self):
        active = maximum = 0
        guard = threading.Lock()
        from shutil import copyfileobj

        def copy(source, destination, length):
            nonlocal active, maximum
            with guard:
                active += 1
                maximum = max(maximum, active)
            try:
                self.assertEqual(source.read(8), b'\x89PNG\r\n\x1a\n')
                source.seek(0)
                time.sleep(0.01)
                return copyfileobj(source, destination, length)
            finally:
                with guard:
                    active -= 1

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch('core.output_handler.is_network_path', return_value=True), \
                    patch('core.output_handler.copyfileobj', side_effect=copy):
                with ThreadPoolExecutor(max_workers=8) as executor:
                    list(executor.map(
                        lambda index: OutputHandler.save_image(
                            Image.new('RGB', (30, 20), (index, 20, 30)), str(root / f'{index}.png')),
                        range(8)))
            self.assertEqual(maximum, 1)
            self.assertEqual(len(list(root.iterdir())), 8)

    def test_network_copy_failure_cleans_reserved_output_and_releases_lock(self):
        def interrupted_copy(source, destination, length):
            destination.write(b'partial')
            raise OSError('network write interrupted')

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input.png'
            Image.new('RGB', (40, 30), 'white').save(source)
            tasks = TaskManager.create_tasks(
                ['hello'], [str(source)], TaskMode.SINGLE_COPY,
                TextStyle('', 12, (0, 0, 0)), (0, 0))
            for parallel in (False, True):
                with self.subTest(parallel=parallel):
                    output = root / str(parallel)
                    execute = (TaskManagerMT.execute_tasks_parallel if parallel
                               else TaskManager.execute_tasks)
                    with patch('core.output_handler.is_network_path', return_value=True):
                        with patch('core.output_handler.copyfileobj', side_effect=interrupted_copy):
                            self.assertEqual(execute(tasks, str(output)), [])
                        self.assertEqual(list(output.iterdir()), [])
                        results = execute(tasks, str(output))
                        self.assertEqual(len(results), 1)
                        with Image.open(results[0]) as loaded:
                            self.assertEqual(loaded.size, (40, 30))


if __name__ == '__main__':
    unittest.main()
