import os
from collections import OrderedDict
from threading import Lock

from PIL import Image

from config.preview_settings import VIDEO_PREVIEW_CACHE_BYTES, VIDEO_PREVIEW_CACHE_ENTRIES
from core.media_processor import VideoFileClip
from core.video_resources import VIDEO_PROCESSING_SLOT


def extract_video_frame(path):
    """读取视频首帧，不加载音轨。"""
    with VideoFileClip(path, audio=False) as video:
        return Image.fromarray(video.get_frame(0)).convert('RGBA')


class VideoFrameCache:
    def __init__(self, max_entries=VIDEO_PREVIEW_CACHE_ENTRIES,
                 max_bytes=VIDEO_PREVIEW_CACHE_BYTES):
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._frames = OrderedDict()
        self._bytes = 0
        self._lock = Lock()

    def load(self, path, cancelled=None):
        normalized = os.path.normcase(os.path.abspath(path))
        stat = os.stat(normalized)
        key = (normalized, stat.st_mtime_ns, stat.st_size)
        with self._lock:
            if key in self._frames:
                self._frames.move_to_end(key)
                return self._frames[key].copy()

        with VIDEO_PROCESSING_SLOT:
            if cancelled is not None and cancelled.is_set():
                return None
            frame = extract_video_frame(normalized)
        size = frame.width * frame.height * 4
        with self._lock:
            for old_key in list(self._frames):
                if old_key[0] == normalized:
                    self._discard(old_key)
            if size <= self.max_bytes and self.max_entries > 0:
                while self._frames and (len(self._frames) >= self.max_entries
                                        or self._bytes + size > self.max_bytes):
                    self._discard(next(iter(self._frames)))
                self._frames[key] = frame.copy()
                self._bytes += size
        return frame

    def _discard(self, key):
        frame = self._frames.pop(key)
        self._bytes -= frame.width * frame.height * 4
        frame.close()
