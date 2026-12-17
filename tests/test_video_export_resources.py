import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from unittest.mock import MagicMock, patch

from core.media_processor import VideoProcessor
from core.models import TextStyle


class TestVideoExportResources(unittest.TestCase):
    def setUp(self):
        self.style = TextStyle('', 24, (255, 255, 255))

    def test_video_jobs_are_serial_before_open_and_use_unique_audio_paths(self):
        active = peak = 0
        lock = Lock()
        audio_paths = []

        def open_video(_path):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(active, peak)
            clip = MagicMock(size=(160, 96), duration=1)

            def close():
                nonlocal active
                with lock:
                    active -= 1
            clip.close.side_effect = close
            return clip

        def write(_path, **options):
            audio_path = Path(options['temp_audiofile'])
            self.assertTrue(audio_path.parent.is_dir())
            self.assertEqual(options['threads'], 2)
            self.assertEqual(options['codec'], 'libx264')
            self.assertEqual(options['audio_codec'], 'aac')
            audio_paths.append(audio_path)
            audio_path.write_bytes(b'audio')
            time.sleep(0.02)

        final = MagicMock()
        final.write_videofile.side_effect = write
        with patch('core.media_processor.VideoFileClip', side_effect=open_video), \
                patch('core.media_processor.ImageProcessor.render_text_overlay', return_value=[]), \
                patch('core.media_processor.ImageClip'), \
                patch('core.media_processor.CompositeVideoClip', return_value=final):
            with ThreadPoolExecutor(max_workers=8) as executor:
                futures = [executor.submit(VideoProcessor.add_text_to_video, 'input.mp4', '',
                                           self.style, (0, 0), f'{index}.mp4') for index in range(4)]
                for future in futures:
                    future.result(timeout=5)
        self.assertEqual(peak, 1)
        self.assertEqual(active, 0)
        self.assertEqual(len(set(audio_paths)), 4)
        self.assertTrue(all(not path.parent.exists() for path in audio_paths))

    def test_constructor_failure_releases_slot_and_temporary_directory(self):
        with patch('core.media_processor.VideoFileClip', side_effect=OSError('open failed')):
            for _ in range(2):
                with self.assertRaisesRegex(OSError, 'open failed'):
                    VideoProcessor.add_text_to_video('input.mp4', '', self.style, (0, 0), 'out.mp4')

    def test_write_and_close_failures_still_close_all_resources(self):
        for close_failure in (False, True):
            with self.subTest(close_failure=close_failure):
                video = MagicMock(size=(160, 96), duration=1)
                text_clip, final = MagicMock(), MagicMock()
                paths = []

                def write(_path, **options):
                    paths.append(Path(options['temp_audiofile']))
                    paths[-1].write_bytes(b'audio')
                    raise OSError('encode failed')

                final.write_videofile.side_effect = write
                if close_failure:
                    final.close.side_effect = OSError('close failed')
                with patch('core.media_processor.VideoFileClip', return_value=video), \
                        patch('core.media_processor.ImageProcessor.render_text_overlay', return_value=[]), \
                        patch('core.media_processor.ImageClip', return_value=text_clip), \
                        patch('core.media_processor.CompositeVideoClip', return_value=final):
                    with self.assertRaises(OSError):
                        VideoProcessor.add_text_to_video('input.mp4', '', self.style, (0, 0), 'out.mp4')
                final.close.assert_called_once()
                text_clip.close.assert_called_once()
                video.close.assert_called_once()
                self.assertFalse(paths[0].parent.exists())


if __name__ == '__main__':
    unittest.main()
