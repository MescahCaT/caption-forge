from threading import Event

from PyQt5.QtCore import QObject, QRunnable, pyqtSignal


class VideoPreviewSignals(QObject):
    finished = pyqtSignal(int, object, str)


class VideoPreviewWorker(QRunnable):
    def __init__(self, request_id, path, cache):
        super().__init__()
        self.request_id = request_id
        self.path = path
        self.cache = cache
        self.cancelled = Event()
        self.signals = VideoPreviewSignals()

    def run(self):
        frame, error = None, ''
        try:
            if not self.cancelled.is_set():
                frame = self.cache.load(self.path, cancelled=self.cancelled)
            if self.cancelled.is_set() and frame is not None:
                frame.close()
                frame = None
        except Exception as exception:
            error = str(exception) or type(exception).__name__
        self.signals.finished.emit(self.request_id, frame, error)
