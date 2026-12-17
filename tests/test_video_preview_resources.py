import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock
from unittest.mock import MagicMock, patch

from PIL import Image

from core.video_preview import VideoFrameCache
from core.media_processor import VideoProcessor
from core.models import TextStyle
from ui.video_preview_worker import VideoPreviewWorker


class TestVideoPreviewResources(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.paths = [self.root / f'{index}.mp4' for index in range(8)]
        for path in self.paths:
            path.write_bytes(b'video')
        self.addCleanup(self.directory.cleanup)

    def test_preview_decoders_have_bounded_concurrency(self):
        active = peak = 0
        lock = Lock()

        def decode(_path):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.02)
            with lock:
                active -= 1
            return Image.new('RGBA', (16, 16))

        cache = VideoFrameCache()
        with patch('core.video_preview.extract_video_frame', side_effect=decode) as extract:
            with ThreadPoolExecutor(max_workers=8) as executor:
                list(executor.map(cache.load, self.paths))
        self.assertEqual(peak, 1)
        self.assertEqual(extract.call_count, 8)

    def test_cancelled_preview_skips_decode_after_waiting(self):
        slot = BoundedSemaphore(1)
        cancelled = Event()
        slot.acquire()
        with patch('core.video_preview.VIDEO_PROCESSING_SLOT', slot), \
                patch('core.video_preview.extract_video_frame') as extract, \
                ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(VideoFrameCache().load, self.paths[0], cancelled)
            cancelled.set()
            slot.release()
            self.assertIsNone(future.result(timeout=2))
        extract.assert_not_called()

    def test_cached_preview_does_not_wait_for_encoding(self):
        cache = VideoFrameCache()
        with patch('core.video_preview.extract_video_frame', return_value=Image.new('RGBA', (16, 16))):
            cache.load(self.paths[0])
        slot = BoundedSemaphore(1)
        slot.acquire()
        try:
            with patch('core.video_preview.VIDEO_PROCESSING_SLOT', slot), \
                    ThreadPoolExecutor(max_workers=1) as executor:
                frame = executor.submit(cache.load, self.paths[0]).result(timeout=1)
                self.assertEqual(frame.size, (16, 16))
        finally:
            slot.release()

    def test_cancelled_decoded_frame_is_closed(self):
        frame = Image.new('RGBA', (16, 16))
        worker = VideoPreviewWorker(1, 'video.mp4', MagicMock())

        def load(_path, **_kwargs):
            worker.cancelled.set()
            return frame

        worker.cache.load.side_effect = load
        worker.run()
        with self.assertRaises(ValueError):
            frame.getpixel((0, 0))

    def test_empty_exception_is_reported_and_slot_released(self):
        worker = VideoPreviewWorker(1, self.paths[0], VideoFrameCache())
        received = []
        worker.signals.finished.connect(lambda *result: received.append(result))
        with patch('core.video_preview.extract_video_frame', side_effect=[
            MemoryError(), Image.new('RGBA', (16, 16))
        ]):
            worker.run()
            worker.run()
        self.assertEqual(received[0], (1, None, 'MemoryError'))
        self.assertIsInstance(received[1][1], Image.Image)

    def test_preview_and_export_share_the_resource_slot(self):
        from core.media_processor import VIDEO_PROCESSING_SLOT as export_slot
        from core.video_preview import VIDEO_PROCESSING_SLOT as preview_slot

        self.assertIs(export_slot, preview_slot)

    def test_failed_export_releases_waiting_preview(self):
        started, release = Event(), Event()

        def fail_open(_path):
            started.set()
            release.wait(2)
            raise OSError('invalid video')

        with patch('core.media_processor.VideoFileClip', side_effect=fail_open), \
                patch('core.video_preview.extract_video_frame',
                      return_value=Image.new('RGBA', (16, 16))):
            with ThreadPoolExecutor(max_workers=2) as executor:
                export = executor.submit(VideoProcessor.add_text_to_video, 'bad.mp4', '',
                                         TextStyle('', 20, (255, 255, 255)), (0, 0), 'out.mp4')
                self.assertTrue(started.wait(1))
                preview = executor.submit(VideoFrameCache().load, self.paths[0])
                release.set()
                with self.assertRaisesRegex(OSError, 'invalid video'):
                    export.result(timeout=2)
                self.assertEqual(preview.result(timeout=2).size, (16, 16))

    def test_failed_preview_releases_waiting_export(self):
        started, release = Event(), Event()

        def fail_decode(_path):
            started.set()
            release.wait(2)
            raise OSError('invalid frame')

        with patch('core.video_preview.extract_video_frame', side_effect=fail_decode), \
                patch('core.media_processor.VideoProcessor._encode_video') as encode:
            with ThreadPoolExecutor(max_workers=2) as executor:
                preview = executor.submit(VideoFrameCache().load, self.paths[0])
                self.assertTrue(started.wait(1))
                export = executor.submit(VideoProcessor.add_text_to_video, 'video.mp4', '',
                                         TextStyle('', 20, (255, 255, 255)), (0, 0), 'out.mp4')
                release.set()
                with self.assertRaisesRegex(OSError, 'invalid frame'):
                    preview.result(timeout=2)
                export.result(timeout=2)
        encode.assert_called_once()


if __name__ == '__main__':
    unittest.main()
