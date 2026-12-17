from threading import BoundedSemaphore

from config.settings import VIDEO_MAX_CONCURRENT


# 预览和导出共享名额，避免同时分配多路高分辨率视频缓冲。
VIDEO_PROCESSING_SLOT = BoundedSemaphore(VIDEO_MAX_CONCURRENT)
