from PyQt5.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QPushButton, QHBoxLayout,
    QSpinBox, QSlider, QColorDialog, QCheckBox, QButtonGroup, QFileDialog, QGridLayout, QScrollArea,
    QComboBox, QInputDialog, QMessageBox, QToolButton, QFrame
)
from PyQt5.QtCore import Qt, QPointF, QRectF, QSize, QEvent, QTimer, QSignalBlocker, QThreadPool, pyqtSignal
from PyQt5.QtGui import QPixmap, QColor, QImage, QIcon
from pathlib import Path
from PIL import Image
from dataclasses import replace
from core.models import TextStyle
from core.media_processor import ImageProcessor
from core.video_preview import VideoFrameCache
from config.settings import DEFAULT_FONT_SIZE, DEFAULT_FONT_COLOR
from config.style_presets import StylePresets
from ui.video_preview_worker import VideoPreviewWorker
from utils.file_utils import is_video

class PreviewCanvas(QLabel):
    position_changed = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.base_pixmap = None
        self.source_image = None
        self.text_to_render = ""
        self.text_style = None
        self.text_position = (50, 50)
        self.text_bounds = None
        self.drag_start = None
        self.setMouseTracking(True)

    def image_point(self, point):
        rect = self.contentsRect()
        width, height = self.base_pixmap.width(), self.base_pixmap.height()
        left = rect.x() + (rect.width() - width) / 2
        top = rect.y() + (rect.height() - height) / 2
        return QPointF((point.x() - left) * self.source_image.width / width,
                       (point.y() - top) * self.source_image.height / height)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.text_bounds is not None:
            point = self.image_point(event.pos())
            left, top, right, bottom = self.text_bounds
            if QRectF(left, top, right - left, bottom - top).contains(point):
                self.drag_start = (point, self.text_position, self.text_bounds)
                self.setCursor(Qt.ClosedHandCursor)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_start is not None:
            point, position, bounds = self.drag_start
            delta = self.image_point(event.pos()) - point
            left, top, right, bottom = bounds
            dx = max(-left, min(round(delta.x()), self.source_image.width - right))
            dy = max(-top, min(round(delta.y()), self.source_image.height - bottom))
            self.position_changed.emit(position[0] + dx, position[1] + dy)
            event.accept()
            return
        if self.text_bounds is not None:
            left, top, right, bottom = self.text_bounds
            hit = QRectF(left, top, right - left, bottom - top).contains(self.image_point(event.pos()))
            self.setCursor(Qt.OpenHandCursor if hit else Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.drag_start is not None:
            self.drag_start = None
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def set_base_image(self, pixmap):
        self.base_pixmap = pixmap
        self.update_display()

    def set_text_style(self, text, style, position):
        self.text_to_render = text
        self.text_style = style
        self.text_position = position
        self.update_display()

    def update_display(self):
        if self.base_pixmap is None:
            return
        if not self.text_to_render or self.source_image is None:
            self.text_bounds = None
            self.drag_start = None
            self.unsetCursor()
            self.setPixmap(self.base_pixmap)
            return
        overlay = ImageProcessor.render_text_overlay(
            self.source_image.size, self.text_to_render, self.text_style, self.text_position
        )
        self.text_bounds = overlay.getchannel('A').getbbox()
        image = Image.alpha_composite(self.source_image, overlay).convert('RGB')
        image = image.resize(
            (self.base_pixmap.width(), self.base_pixmap.height()), Image.Resampling.LANCZOS
        )
        data = image.tobytes('raw', 'RGB')
        qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888)
        self.setPixmap(QPixmap.fromImage(qimage))

class PreviewEditor(QWidget):
    style_changed = pyqtSignal(TextStyle)

    def __init__(self, preset_store=None):
        super().__init__()
        self.preset_store = preset_store if preset_store is not None else StylePresets()
        self.presets = {}
        self.editing_preset = None
        self.current_media = None
        self.current_text = ""
        self.canvas_size = None
        self.canvas_background = (255, 255, 255)
        self.current_style = TextStyle('', DEFAULT_FONT_SIZE, DEFAULT_FONT_COLOR)
        self.text_position = (50, 50)
        self._preview_request = 0
        self._preview_jobs = {}
        self._video_cache = VideoFrameCache()
        self.resize_timer = QTimer(self)
        self.resize_timer.setSingleShot(True)
        self.resize_timer.setInterval(70)
        self.resize_timer.timeout.connect(self.fit_preview)
        self.init_ui()
        self.set_style(self.current_style)
        self.load_presets()

    def init_ui(self):
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(self._create_preset_controls())

        toolbar = self._create_toolbar()
        layout.addWidget(toolbar)
        self.advanced_styles = QScrollArea()
        self.advanced_styles.setFrameShape(QFrame.NoFrame)
        self.advanced_styles.setWidgetResizable(True)
        self.advanced_styles.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.advanced_styles.setFixedHeight(108)
        self.advanced_styles.setWidget(self._create_style_controls())
        layout.addWidget(self.advanced_styles)
        self.advanced_styles.hide()

        self.canvas = PreviewCanvas()
        self.canvas.position_changed.connect(self.on_position_changed)
        self.canvas.setToolTip("按住文字拖动位置")
        self.canvas.setAlignment(Qt.AlignCenter)
        self.canvas.setObjectName('previewCanvas')
        self.canvas.setMinimumSize(1, 1)
        self.canvas.setWordWrap(True)
        self.canvas.setText("添加素材，在这里预览配字效果")
        self.scroll = QScrollArea()
        self.scroll.setObjectName('previewScroll')
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.viewport().setObjectName('previewViewport')
        self.scroll.viewport().installEventFilter(self)
        self.scroll.setWidget(self.canvas)
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.scroll, 1)
        self.preview_info = QLabel("实时预览 · 彩色 Emoji · 可拖动文字")
        self.preview_info.setObjectName('previewInfo')
        layout.addWidget(self.preview_info)
        self.setLayout(layout)

    def _create_preset_controls(self):
        layout = QHBoxLayout()
        layout.addWidget(QLabel("文字样式"))
        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumContentsLength(12)
        self.preset_combo.setIconSize(QSize(64, 24))
        self.preset_combo.activated[int].connect(self.apply_preset)
        layout.addWidget(self.preset_combo, 1)
        self.save_preset_btn = QPushButton("保存当前样式")
        self.save_preset_btn.clicked.connect(self.save_preset)
        layout.addWidget(self.save_preset_btn)
        self.update_preset_btn = QPushButton("更新样式")
        self.update_preset_btn.setEnabled(False)
        self.update_preset_btn.clicked.connect(self.update_preset)
        layout.addWidget(self.update_preset_btn)
        return layout

    def load_presets(self):
        try:
            self.presets = self.preset_store.load()
            self.save_preset_btn.setEnabled(True)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            self.save_preset_btn.setEnabled(False)
            QMessageBox.warning(self, "读取样式失败", str(error))
        self.refresh_presets()

    def refresh_presets(self, selected=None):
        self.editing_preset = selected
        self.update_preset_btn.setEnabled(selected is not None and self.save_preset_btn.isEnabled())
        self.update_preset_btn.setToolTip(f"将当前设置保存到“{selected}”" if selected else "先选择一个已保存的样式")
        self.preset_combo.clear()
        self.preset_combo.addItem("自定义样式 · 选择已保存的效果", None)
        for name in sorted(self.presets):
            self.preset_combo.addItem(self.preset_icon(self.presets[name]), name, name)
        if selected is not None:
            self.preset_combo.setCurrentIndex(self.preset_combo.findData(selected))

    @staticmethod
    def preset_icon(style):
        sample = replace(style, font_size=20, char_spacing=0, align='left', border_width=min(1, style.border_width))
        background = (103, 118, 140, 255) if sum(style.color) > 540 else (238, 242, 248, 255)
        image = Image.new('RGBA', (140, 44), background)
        overlay = ImageProcessor.render_text_overlay(image.size, 'Aa', sample, (10, 5))
        image = Image.alpha_composite(image, overlay).convert('RGB')
        data = image.tobytes('raw', 'RGB')
        qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888)
        return QIcon(QPixmap.fromImage(qimage))

    def save_preset(self):
        if not self.save_preset_btn.isEnabled():
            return
        name, accepted = QInputDialog.getText(self, "保存自定义样式", "样式名称：")
        name = name.strip()
        if not accepted or not name:
            return
        if name in self.presets and QMessageBox.question(
            self, "覆盖样式", f"是否覆盖“{name}”？", QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        ) != QMessageBox.Yes:
            return
        self.persist_preset(name)

    def update_preset(self):
        if self.update_preset_btn.isEnabled() and self.editing_preset in self.presets:
            self.persist_preset(self.editing_preset)

    def persist_preset(self, name):
        presets = {**self.presets, name: replace(self.current_style)}
        try:
            self.preset_store.save(presets)
        except OSError as error:
            QMessageBox.warning(self, "保存样式失败", str(error))
            return
        self.presets = presets
        self.refresh_presets(name)

    def apply_preset(self, index):
        name = self.preset_combo.itemData(index)
        if name is None:
            return
        style = self.presets[name]
        if style.font_path and not Path(style.font_path).is_file():
            QMessageBox.warning(self, "字体文件不存在", "请重新选择字体后保存该样式。")
            return
        self.editing_preset = name
        self.update_preset_btn.setEnabled(self.save_preset_btn.isEnabled())
        self.update_preset_btn.setToolTip(f"将当前设置保存到“{name}”")
        self.set_style(replace(style))
        self.render_text_preview()
        self.style_changed.emit(self.current_style)

    def _create_toolbar(self):
        toolbar = QWidget()
        toolbar.setObjectName('styleToolbar')
        layout = QHBoxLayout()
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        self.size_slider = QSlider(Qt.Horizontal)
        self.size_slider.setRange(10, 200)
        self.size_slider.setMinimumWidth(70)
        self.size_slider.setMaximumWidth(180)
        self.size_slider.valueChanged.connect(self.on_toolbar_change)
        self.size_label = QLabel()
        self.size_label.setMinimumWidth(28)

        self.bold_btn = QPushButton("B")
        self.bold_btn.setCheckable(True)
        self.bold_btn.setFixedWidth(32)
        self.bold_btn.setToolTip("加粗")
        self.bold_btn.setStyleSheet("font-weight: bold;")
        self.bold_btn.toggled.connect(self.on_toolbar_change)

        self.color_btn = QPushButton()
        self.color_btn.setFixedWidth(28)
        self.color_btn.setToolTip("文字颜色")
        self.color_btn.setAccessibleName("文字颜色")
        self.color_btn.clicked.connect(self.select_text_color)

        self.bg_check = QCheckBox("背景")
        self.bg_check.setChecked(False)
        self.bg_check.toggled.connect(self.on_toolbar_change)

        self.align_group = QButtonGroup(self)
        self.align_left = QPushButton("左")
        self.align_left.setCheckable(True)
        self.align_left.setChecked(True)
        self.align_left.setFixedWidth(32)
        self.align_left.setToolTip("左对齐")
        self.align_left.setAccessibleName("左对齐")

        self.align_center = QPushButton("中")
        self.align_center.setCheckable(True)
        self.align_center.setFixedWidth(32)
        self.align_center.setToolTip("居中对齐")
        self.align_center.setAccessibleName("居中对齐")

        self.align_right = QPushButton("右")
        self.align_right.setCheckable(True)
        self.align_right.setFixedWidth(32)
        self.align_right.setToolTip("右对齐")
        self.align_right.setAccessibleName("右对齐")

        self.align_group.addButton(self.align_left, 0)
        self.align_group.addButton(self.align_center, 1)
        self.align_group.addButton(self.align_right, 2)
        for button in (self.bold_btn, self.align_left, self.align_center, self.align_right):
            button.setObjectName('compactButton')
        self.align_group.buttonClicked.connect(self.on_toolbar_change)

        layout.addWidget(QLabel("字号:"))
        layout.addWidget(self.size_slider)
        layout.addWidget(self.size_label)
        layout.addWidget(self.bold_btn)
        layout.addWidget(self.color_btn)
        layout.addWidget(self.bg_check)
        layout.addWidget(self.align_left)
        layout.addWidget(self.align_center)
        layout.addWidget(self.align_right)
        layout.addStretch()
        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setObjectName('disclosure')
        self.advanced_toggle.setText("更多样式")
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.advanced_toggle.setArrowType(Qt.RightArrow)
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(self.toggle_advanced_styles)
        layout.addWidget(self.advanced_toggle)

        toolbar.setLayout(layout)
        return toolbar

    def _create_style_controls(self):
        panel = QWidget()
        panel.setObjectName('advancedStyles')
        layout = QGridLayout(panel)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(4)
        font_btn = QPushButton("选择字体")
        font_btn.clicked.connect(self.select_font)
        self.font_label = QLabel("系统默认")
        self.font_label.setMaximumWidth(130)
        self.font_label.setObjectName('muted')
        layout.addWidget(font_btn, 1, 0, Qt.AlignLeft)
        layout.addWidget(self.font_label, 1, 1)
        for column, (title, field) in enumerate([
            ("背景色", "bg_color"), ("描边色", "border_color")
        ], 2):
            button = QPushButton(title)
            button.clicked.connect(lambda _checked, name=field: self.select_style_color(name))
            layout.addWidget(button, 1, column, Qt.AlignLeft)
        self.line_spin = QSpinBox()
        self.line_spin.setRange(0, 50)
        self.char_spin = QSpinBox()
        self.char_spin.setRange(0, 20)
        self.border_spin = QSpinBox()
        self.border_spin.setRange(0, 10)
        self.border_spin.setSuffix(" px")
        self.border_spin.setSpecialValueText("无描边")
        self.border_spin.setAccessibleName("描边粗细")
        self.radius_spin = QSpinBox()
        self.radius_spin.setRange(0, 100)
        self.radius_spin.setSuffix(" px")
        self.radius_spin.setAccessibleName("背景圆角")
        for index, (title, spin) in enumerate([
            ("背景圆角", self.radius_spin), ("描边粗细", self.border_spin),
            ("行间距", self.line_spin), ("字间距", self.char_spin)
        ]):
            row = QHBoxLayout()
            row.addWidget(QLabel(title))
            row.addWidget(spin)
            layout.addLayout(row, (index // 2) * 2, (index % 2) * 2, 1, 2)
            spin.valueChanged.connect(self.on_toolbar_change)
        return panel

    def toggle_advanced_styles(self, expanded):
        self.advanced_styles.setVisible(expanded)
        self.advanced_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)

    def set_style(self, style):
        controls = [
            self.size_slider, self.bold_btn, self.bg_check, self.line_spin,
            self.char_spin, self.border_spin, self.radius_spin, self.align_left,
            self.align_center, self.align_right
        ]
        blockers = [QSignalBlocker(control) for control in controls]
        self.current_style = style
        self.size_slider.setValue(style.font_size)
        self.size_label.setText(str(style.font_size))
        self.bold_btn.setChecked(style.bold)
        self.bg_check.setChecked(style.bg_color[3] > 0)
        self.line_spin.setValue(style.line_spacing)
        self.char_spin.setValue(style.char_spacing)
        self.border_spin.setValue(style.border_width)
        self.radius_spin.setValue(style.bg_radius)
        self.align_group.button(['left', 'center', 'right'].index(style.align)).setChecked(True)
        self.font_label.setText(Path(style.font_path).name if style.font_path else "系统默认")
        self.font_label.setToolTip(style.font_path or "系统默认字体")
        self.color_btn.setStyleSheet(f"background-color: {QColor(*style.color).name()}; border: 2px solid #ccd7e6; border-radius: 6px;")
        del blockers

    def apply_style(self, **changes):
        if self.editing_preset is not None:
            self.preset_combo.setItemText(0, f"修改中 · {self.editing_preset}")
        self.preset_combo.setCurrentIndex(0)
        self.set_style(replace(self.current_style, **changes))
        self.render_text_preview()
        self.style_changed.emit(self.current_style)

    def select_font(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择字体文件", "", "字体文件 (*.ttf *.otf)")
        if path:
            self.apply_style(font_path=path)

    def select_style_color(self, field):
        color = QColorDialog.getColor(QColor(*getattr(self.current_style, field)), self)
        if color.isValid():
            value = (color.red(), color.green(), color.blue())
            if field == 'bg_color':
                value += (255,)
            self.apply_style(**{field: value})

    def select_text_color(self):
        self.select_style_color('color')

    def on_toolbar_change(self):
        bg_color = self.current_style.bg_color
        if self.bg_check.isChecked() and bg_color[3] == 0:
            bg_color = (0, 0, 0, 180)
        elif not self.bg_check.isChecked():
            bg_color = (0, 0, 0, 0)
        self.apply_style(
            font_size=self.size_slider.value(),
            bold=self.bold_btn.isChecked(),
            align=['left', 'center', 'right'][self.align_group.checkedId()],
            line_spacing=self.line_spin.value(),
            char_spacing=self.char_spin.value(),
            border_width=self.border_spin.value(),
            bg_radius=self.radius_spin.value(),
            bg_color=bg_color
        )

    def clear_preview(self):
        self._invalidate_video_preview()
        self.current_media = None
        self.current_text = ""
        self.canvas_size = None
        self._reset_canvas()
        self.canvas.setText("添加素材，在这里预览配字效果")
        self.preview_info.setText("实时预览 · 彩色 Emoji · 可拖动文字")

    def _invalidate_video_preview(self):
        self._preview_request += 1
        for job in self._preview_jobs.values():
            job.cancelled.set()

    def _reset_canvas(self):
        self.resize_timer.stop()
        self.canvas.base_pixmap = None
        self.canvas.source_image = None
        self.canvas.text_to_render = ""
        self.canvas.text_bounds = None
        self.canvas.drag_start = None
        self.canvas.unsetCursor()
        self.canvas.clear()
        self.canvas.setMinimumSize(1, 1)
        self.canvas.setMaximumSize(16777215, 16777215)
        self.scroll.setWidgetResizable(True)

    def refresh_preview(self):
        if self.canvas_size:
            self.load_text_canvas(self.canvas_size, self.canvas_background,
                                  self.current_text, self.current_style)
        elif self.current_media:
            self.load_preview(self.current_media, self.current_text, self.current_style)

    def load_text_canvas(self, size, background, text, style):
        self._invalidate_video_preview()
        self.canvas.drag_start = None
        self.canvas.unsetCursor()
        self.current_media = None
        self.canvas_size = size
        self.canvas_background = background
        self.current_text = text
        self.set_style(style)
        self.canvas.source_image = Image.new('RGB', size, background).convert('RGBA')
        self.canvas.base_pixmap = None
        self.canvas.text_to_render = text
        fitted_style, fits = ImageProcessor.fit_text_style(size, text, style)
        self.canvas.text_style = fitted_style
        self.text_position = ImageProcessor.center_text_position(size, text, fitted_style)
        self.canvas.text_position = self.text_position
        self.fit_preview()
        self._set_text_canvas_info(fitted_style, fits)

    def _set_text_canvas_info(self, fitted_style, fits):
        width, height = self.canvas_size
        message = f"纯文字图片 · {width} × {height} · 拖动文字调整位置"
        if fitted_style.font_size < self.current_style.font_size:
            message += f" · 自动适配字号 {fitted_style.font_size}"
        if not fits:
            message += " · 文字仍超出画布"
        self.preview_info.setText(message)

    def load_preview(self, media_path: str, text: str, style: TextStyle):
        self._invalidate_video_preview()
        self._reset_canvas()
        self.current_media = media_path
        self.canvas_size = None
        self.current_text = text
        self.set_style(style)
        if not media_path:
            self.clear_preview()
            return

        if is_video(media_path):
            self.canvas.setText("正在读取视频预览…")
            self.preview_info.setText("视频首帧 · 加载中")
            worker = VideoPreviewWorker(self._preview_request, media_path, self._video_cache)
            worker.signals.finished.connect(self._on_video_frame)
            self._preview_jobs[self._preview_request] = worker
            QThreadPool.globalInstance().start(worker)
            return

        try:
            with Image.open(media_path) as source:
                self._show_preview_image(source.convert('RGBA'))
        except Exception as e:
            self._show_preview_error(str(e))

    def _on_video_frame(self, request_id, frame, error):
        self._preview_jobs.pop(request_id, None)
        if request_id != self._preview_request:
            return
        if error:
            self._show_preview_error(error)
        elif frame is not None:
            self._show_preview_image(frame, video=True)

    def _show_preview_image(self, source, video=False):
        self.canvas.source_image = source
        self.canvas.base_pixmap = None
        self.canvas.text_to_render = self.current_text
        self.canvas.text_style = self.current_style
        self.canvas.text_position = self.text_position
        self.fit_preview()
        label = "视频首帧 · " if video else ""
        self.preview_info.setText(
            f"{label}{source.width} × {source.height} · 拖动文字调整位置"
        )

    def _show_preview_error(self, error):
        self._reset_canvas()
        self.canvas.setText(f"预览加载失败: {error}")
        self.preview_info.setText("读取失败 · 可点击刷新预览重试")

    def closeEvent(self, event):
        self._invalidate_video_preview()
        super().closeEvent(event)

    def eventFilter(self, watched, event):
        if (watched is self.scroll.viewport() and event.type() == QEvent.Resize
                and self.canvas.source_image is not None):
            self.resize_timer.start()
        return super().eventFilter(watched, event)

    def fit_preview(self):
        source = self.canvas.source_image
        if source is None:
            return
        viewport = self.scroll.viewport()
        max_width, max_height = (viewport.width() - 16, viewport.height() - 16) if self.isVisible() else (700, 600)
        scale = min(1, max(1, max_width) / source.width, max(1, max_height) / source.height)
        size = (max(1, int(source.width * scale)), max(1, int(source.height * scale)))
        if self.canvas.base_pixmap is not None and self.canvas.base_pixmap.size() == QSize(*size):
            return
        image = source.convert('RGB').resize(size, Image.Resampling.LANCZOS)
        data = image.tobytes('raw', 'RGB')
        qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimage)
        self.canvas.drag_start = None
        self.scroll.setWidgetResizable(False)
        self.canvas.setFixedSize(pixmap.size())
        self.canvas.set_base_image(pixmap)

    def render_text_preview(self):
        if self.canvas_size:
            fitted_style, fits = ImageProcessor.fit_text_style(
                self.canvas_size, self.current_text, self.current_style
            )
            self.canvas.text_style = fitted_style
            self.text_position = ImageProcessor.center_text_position(
                self.canvas_size, self.current_text, fitted_style
            )
            self._set_text_canvas_info(fitted_style, fits)
        self.canvas.set_text_style(
            self.current_text,
            self.canvas.text_style if self.canvas_size else self.current_style,
            self.text_position
        )

    def get_final_position(self) -> tuple[int, int]:
        return self.text_position

    def on_position_changed(self, x, y):
        self.text_position = (x, y)
        style = self.current_style
        if self.canvas_size:
            style, _ = ImageProcessor.fit_text_style(self.canvas_size, self.current_text, style)
        self.canvas.set_text_style(self.current_text, style, self.text_position)
