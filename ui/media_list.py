from collections import deque
from pathlib import Path

from PyQt5.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QItemSelectionModel, pyqtSignal
from PyQt5.QtGui import QIcon, QImage, QImageReader, QPixmap
from PyQt5.QtWidgets import QListWidget, QListWidgetItem, QStyle, QAbstractItemView

from config.settings import IMAGE_FORMATS


class ThumbnailSignals(QObject):
    finished = pyqtSignal(int, QImage)


class ThumbnailJob(QRunnable):
    def __init__(self, path, generation):
        super().__init__()
        self.path = str(path)
        self.generation = generation
        self.signals = ThumbnailSignals()

    def run(self):
        reader = QImageReader(self.path)
        size = reader.size()
        image = QImage()
        if size.isValid():
            reader.setScaledSize(size.scaled(84, 84, Qt.KeepAspectRatio))
            image = reader.read()
        self.signals.finished.emit(self.generation, image)


class MediaList(QListWidget):
    """后台生成素材缩略图，保留完整路径提示。"""

    SOURCE_ROLE = Qt.UserRole + 2
    DETAIL_ROLE = Qt.UserRole + 3

    def __init__(self):
        super().__init__()
        self.setObjectName('mediaList')
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setIconSize(QSize(42, 42))
        self.setTextElideMode(Qt.ElideMiddle)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pending = deque()
        self.generation = 0
        self.active_thumbnail = None
        self.thumbnail_timer = QTimer(self)
        self.thumbnail_timer.setInterval(10)
        self.thumbnail_timer.timeout.connect(self.load_next_thumbnail)

    def add_media(self, path):
        item = QListWidgetItem(self.style().standardIcon(QStyle.SP_FileIcon), Path(path).name)
        item.setToolTip(str(path))
        item.setSizeHint(QSize(0, 58))
        item.setData(Qt.UserRole, self.count())
        item.setData(Qt.UserRole + 1, "pending")
        item.setData(self.SOURCE_ROLE, str(path))
        item.setData(self.DETAIL_ROLE, "")
        self.addItem(item)
        if Path(path).suffix.lower() in IMAGE_FORMATS:
            self.pending.append((item, path))
            self.thumbnail_timer.start()

    def load_next_thumbnail(self):
        self.thumbnail_timer.stop()
        if not self.pending or self.active_thumbnail is not None:
            return
        item, path = self.pending.popleft()
        job = ThumbnailJob(path, self.generation)
        self.active_thumbnail = (job, item)
        job.signals.finished.connect(self.finish_thumbnail)
        QThreadPool.globalInstance().start(job)

    def finish_thumbnail(self, generation, image):
        _, item = self.active_thumbnail
        if generation == self.generation and not image.isNull():
            item.setIcon(QIcon(QPixmap.fromImage(image)))
        self.active_thumbnail = None
        if self.pending:
            self.thumbnail_timer.start()

    def set_result(self, media_index, success, detail):
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.UserRole) == media_index:
                item.setData(Qt.UserRole + 1, "completed" if success else "failed")
                item.setData(self.DETAIL_ROLE, detail)
                path = item.data(self.SOURCE_ROLE)
                name = Path(path).name
                item.setText(("✓ 已完成 · " if success else "失败 · ") + name)
                item.setToolTip(path + ("\n输出: " if success else "\n失败原因: ") + detail)
                if success:
                    self.blockSignals(True)
                    selected = item.isSelected()
                    current = item is self.currentItem()
                    self.takeItem(row)
                    self.insertItem(0, item)
                    item.setSelected(selected)
                    if current:
                        self.setCurrentItem(item, QItemSelectionModel.NoUpdate)
                    self.blockSignals(False)
                return

    def clear(self):
        self.thumbnail_timer.stop()
        self.generation += 1
        self.pending.clear()
        super().clear()
