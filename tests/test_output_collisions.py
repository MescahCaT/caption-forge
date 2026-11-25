import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from core.models import TaskMode, TextStyle
from core.output_handler import OutputHandler
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT


class TestOutputCollisions(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.sources = []
        for index in range(3):
            source = self.root / f'0a6615_original-{index}.png'
            Image.new('RGB', (80, 60), (index * 70, 30, 40)).save(source)
            self.sources.append(str(source))
        self.style = TextStyle('', 16, (255, 255, 255))

    def tearDown(self):
        self.directory.cleanup()

    def execute(self, tasks, output, parallel, callbacks):
        arguments = {'task_callback': lambda *args: callbacks.append(args)}
        if parallel:
            return TaskManagerMT.execute_tasks_parallel(tasks, str(output), **arguments)
        return TaskManager.execute_tasks(tasks, str(output), **arguments)

    def test_shared_prefix_sources_produce_one_file_per_success(self):
        tasks = TaskManager.create_tasks(
            ['Tengo35 anos', 'Tengo36 anos', 'Tengo37 anos'], self.sources,
            TaskMode.ONE_TO_ONE, self.style, (2, 2))
        for parallel in (False, True):
            with self.subTest(parallel=parallel):
                output = self.root / str(parallel)
                callbacks = []
                results = self.execute(tasks, output, parallel, callbacks)
                self.assertEqual(len(results), 3)
                self.assertEqual(len(set(results)), 3)
                self.assertEqual(len(list(output.iterdir())), 3)
                self.assertEqual(sum(success for _, success, _ in callbacks), 3)
                for result in results:
                    with Image.open(result) as image:
                        self.assertEqual(image.size, (80, 60))

    def test_duplicate_names_existing_files_and_second_run_never_overwrite(self):
        tasks = TaskManager.create_tasks(
            ['text'], [self.sources[0]] * 3,
            TaskMode.SINGLE_COPY, self.style, (2, 2))
        for parallel in (False, True):
            with self.subTest(parallel=parallel):
                output = OutputHandler.create_output_directory(str(self.root / str(parallel)))
                existing = output / tasks[0].output_name
                existing.write_bytes(b'keep existing output')
                first = self.execute(tasks, output, parallel, [])
                first_bytes = {path: Path(path).read_bytes() for path in first}
                second = self.execute(tasks, output, parallel, [])
                self.assertEqual(len(set(first + second)), 6)
                self.assertEqual(len(list(output.iterdir())), 7)
                self.assertEqual(existing.read_bytes(), b'keep existing output')
                self.assertEqual({path: Path(path).read_bytes() for path in first}, first_bytes)

    def test_failed_write_removes_only_reserved_output(self):
        tasks = TaskManager.create_tasks(
            ['text'], self.sources[:1], TaskMode.SINGLE_COPY, self.style, (2, 2))

        def fail_save(image, output_path):
            Path(output_path).write_bytes(b'partial')
            raise OSError('write interrupted')

        for parallel in (False, True):
            with self.subTest(parallel=parallel):
                output = OutputHandler.create_output_directory(str(self.root / str(parallel)))
                existing = output / tasks[0].output_name
                existing.write_bytes(b'keep')
                callbacks = []
                with patch.object(OutputHandler, 'save_image', side_effect=fail_save):
                    results = self.execute(tasks, output, parallel, callbacks)
                self.assertEqual(results, [])
                self.assertEqual(list(output.iterdir()), [existing])
                self.assertEqual(existing.read_bytes(), b'keep')
                self.assertEqual(len(callbacks), 1)
                self.assertFalse(callbacks[0][1])
                self.assertIn('write interrupted', callbacks[0][2])

    def test_atomic_reservation_handles_parallel_case_insensitive_names(self):
        output = OutputHandler.create_output_directory(str(self.root / 'reserved'))
        with ThreadPoolExecutor(max_workers=8) as executor:
            paths = list(executor.map(
                lambda _: OutputHandler.reserve_output_path(output, 'same.png'), range(24)))
        self.assertEqual(len({str(path).casefold() for path in paths}), 24)
        self.assertTrue(all(Path(path).is_file() for path in paths))
        existing = output / 'UPPER.png'
        existing.write_bytes(b'keep')
        reserved = OutputHandler.reserve_output_path(output, 'upper.png')
        self.assertNotEqual(str(existing).casefold(), str(reserved).casefold())
        self.assertEqual(existing.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
