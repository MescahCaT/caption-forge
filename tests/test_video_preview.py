import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PyQt5.QtCore import QSettings, QThreadPool
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from config.style_presets import StylePresets
from core.media_processor import VideoFileClip
from core.video_preview import VideoFrameCache, extract_video_frame
from ui.preview_editor import PreviewEditor

try:
    from moviepy.editor import ColorClip
except ImportError:
    from moviepy import ColorClip


class TestVideoPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.directory = tempfile.TemporaryDirectory()
        cls.root = Path(cls.directory.name)
        cls.video = cls.root / '素材.mp4'
        clip = ColorClip(size=(320, 180), color=(20, 80, 140), duration=0.3)
        try:
            clip.write_videofile(str(cls.video), fps=10, codec='libx264', audio=False, logger=None)
        finally:
            clip.close()
        cls.picture = cls.root / 'picture.png'
        Image.new('RGB', (200, 150), 'green').save(cls.picture)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def setUp(self):
        settings = QSettings(str(self.root / 'styles.ini'), QSettings.IniFormat)
        self.editor = PreviewEditor(StylePresets(settings))
        self.releases = []

    def tearDown(self):
        for release in self.releases:
            release.set()
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.app.processEvents()
        self.editor.close()
        self.editor.deleteLater()
        self.app.processEvents()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            QTest.qWait(10)
        self.assertTrue(predicate())

    def test_real_video_frame_and_live_text_style(self):
        with VideoFileClip(str(self.video), audio=False) as video:
            size = tuple(video.size)
        frame = extract_video_frame(str(self.video))
        self.assertEqual(frame.size, size)
        self.assertEqual(frame.mode, 'RGBA')
        self.editor.load_preview(str(self.video), 'Initial', self.editor.current_style)
        self.assertIsNone(self.editor.canvas.source_image)
        self.editor.current_text = 'Latest'
        self.editor.apply_style(font_size=28, color=(255, 100, 0))
        self.wait_for(lambda: not self.editor._preview_jobs)
        self.assertEqual(self.editor.canvas.source_image.size, size)
        self.assertEqual(self.editor.canvas.text_to_render, 'Latest')
        self.assertEqual(self.editor.canvas.text_style.font_size, 28)
        self.assertIsNotNone(self.editor.canvas.pixmap())
        self.assertIsNotNone(self.editor.canvas.text_bounds)
        with patch('core.video_preview.extract_video_frame') as extract:
            self.editor.apply_style(font_size=30)
            self.editor.on_position_changed(30, 40)
            self.editor.refresh_preview()
            self.wait_for(lambda: not self.editor._preview_jobs)
        extract.assert_not_called()
        self.assertEqual(self.editor.canvas.text_position, (30, 40))

    def test_background_load_ignores_previous_video(self):
        started, release = Event(), Event()
        self.releases.append(release)

        def load(path, **_kwargs):
            if path == 'first.mp4':
                started.set()
                release.wait(4)
                return Image.new('RGBA', (120, 80), 'red')
            return Image.new('RGBA', (180, 100), 'blue')

        with patch.object(self.editor._video_cache, 'load', side_effect=load):
            self.editor.load_preview('first.mp4', 'Old', self.editor.current_style)
            self.assertTrue(started.wait(2))
            self.editor.load_preview('second.mp4', 'New', self.editor.current_style)
            release.set()
            self.wait_for(lambda: not self.editor._preview_jobs)
            self.assertEqual(self.editor.canvas.source_image.size, (180, 100))
        self.assertEqual(self.editor.current_media, 'second.mp4')
        self.assertEqual(self.editor.canvas.source_image.getpixel((0, 0)), (0, 0, 255, 255))
        self.assertEqual(self.editor.current_text, 'New')

    def test_pending_video_cannot_replace_image_text_canvas_or_clear(self):
        for target in ('image', 'text', 'clear'):
            with self.subTest(target=target):
                started, release = Event(), Event()
                self.releases.append(release)

                def load(_path, **_kwargs):
                    started.set()
                    release.wait(4)
                    return Image.new('RGBA', (120, 80), 'red')

                with patch.object(self.editor._video_cache, 'load', side_effect=load):
                    self.editor.load_preview('slow.mp4', '', self.editor.current_style)
                    self.assertTrue(started.wait(2))
                    if target == 'image':
                        self.editor.load_preview(str(self.picture), '', self.editor.current_style)
                    elif target == 'text':
                        self.editor.load_text_canvas((100, 90), 'white', '', self.editor.current_style)
                    else:
                        self.editor.clear_preview()
                    release.set()
                    self.wait_for(lambda: not self.editor._preview_jobs)
                expected = {'image': (200, 150), 'text': (100, 90), 'clear': None}[target]
                source = self.editor.canvas.source_image
                self.assertEqual(source.size if source else None, expected)

    def test_failed_video_can_refresh_without_losing_style(self):
        style = replace(self.editor.current_style, font_size=28)
        with patch.object(self.editor._video_cache, 'load', side_effect=[
            OSError('暂时无法读取'), Image.new('RGBA', (200, 150), 'blue')
        ]):
            self.editor.load_preview('retry.mp4', 'Keep text', style)
            self.wait_for(lambda: not self.editor._preview_jobs)
            self.assertIn('暂时无法读取', self.editor.canvas.text())
            self.assertEqual(self.editor.current_media, 'retry.mp4')
            self.assertEqual(self.editor.current_text, 'Keep text')
            self.editor.refresh_preview()
            self.wait_for(lambda: not self.editor._preview_jobs)
        self.assertEqual(self.editor.canvas.source_image.size, (200, 150))
        self.assertEqual(self.editor.canvas.text_style, style)

    def test_image_preview_keeps_existing_rendering(self):
        with patch('core.video_preview.extract_video_frame') as extract:
            self.editor.load_preview(str(self.picture), 'Image', self.editor.current_style)
        extract.assert_not_called()
        self.assertEqual(self.editor.canvas.source_image.size, (200, 150))
        self.assertEqual(self.editor.canvas.source_image.getpixel((0, 0)), (0, 128, 0, 255))
        self.assertEqual(self.editor.canvas.text_to_render, 'Image')


class TestVideoFrameCache(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.paths = [self.root / f'{index}.mp4' for index in range(3)]
        for path in self.paths:
            path.write_bytes(b'video')

    def tearDown(self):
        self.directory.cleanup()

    def test_normalized_paths_and_file_changes_invalidate(self):
        cache = VideoFrameCache()
        path = self.paths[0]
        with patch('core.video_preview.extract_video_frame', return_value=Image.new('RGBA', (10, 10))) as extract:
            first = cache.load(str(path))
            first.putpixel((0, 0), (255, 0, 0, 255))
            cached = cache.load(str(path.parent / '.' / path.name))
            self.assertNotEqual(cached.getpixel((0, 0)), first.getpixel((0, 0)))
            self.assertEqual(extract.call_count, 1)
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
            cache.load(str(path))
            self.assertEqual(extract.call_count, 2)
            path.write_bytes(b'larger video')
            cache.load(str(path))
            self.assertEqual(extract.call_count, 3)
            self.assertEqual(len(cache._frames), 1)

    def test_lru_entry_and_byte_limits(self):
        for cache in (VideoFrameCache(max_entries=2), VideoFrameCache(max_bytes=800)):
            with self.subTest(limit=cache.max_bytes), patch(
                'core.video_preview.extract_video_frame', return_value=Image.new('RGBA', (10, 10))
            ) as extract:
                cache.load(str(self.paths[0]))
                cache.load(str(self.paths[1]))
                cache.load(str(self.paths[0]))
                cache.load(str(self.paths[2]))
                self.assertEqual(len(cache._frames), 2)
                self.assertEqual(cache._bytes, 800)
                cache.load(str(self.paths[1]))
                self.assertEqual(extract.call_count, 4)
        with patch('core.video_preview.extract_video_frame', return_value=Image.new('RGBA', (10, 10))) as extract:
            cache = VideoFrameCache(max_bytes=399)
            cache.load(str(self.paths[0]))
            cache.load(str(self.paths[0]))
            self.assertEqual(len(cache._frames), 0)
            self.assertEqual(extract.call_count, 2)

    def test_decode_failure_is_not_cached(self):
        cache = VideoFrameCache()
        with patch('core.video_preview.extract_video_frame', side_effect=[
            OSError('failed'), Image.new('RGBA', (10, 10))
        ]) as extract:
            with self.assertRaises(OSError):
                cache.load(str(self.paths[0]))
            cache.load(str(self.paths[0]))
        self.assertEqual(extract.call_count, 2)


if __name__ == '__main__':
    unittest.main()
