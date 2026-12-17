from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QTextEdit, QFileDialog, QMenu,
    QComboBox, QProgressBar, QMessageBox, QCheckBox, QSpinBox, QToolButton, QScrollArea, QFrame,
    QColorDialog
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtGui import QDragEnterEvent, QDropEvent
import sys
from pathlib import Path
from datetime import datetime
from config.output_naming import NamingPreferences, NamingRule
from config.settings import RECURSIVE_OUTPUT_FOLDER
from core.models import TaskMode, TextStyle
from core.task_manager import TaskManager
from core.task_manager_mt import TaskManagerMT
from core.input_handler import InputHandler
from core.media_processor import ImageProcessor
from core.output_handler import OutputHandler
from utils.validator import validate_task_count
from ui.preview_editor import PreviewEditor
from ui.media_list import MediaList
from ui.theme import LIGHT_THEME
from ui.naming_dialog import NamingDialog
from ui.music_panel import MusicPanel
from core.music import MusicBindings
from utils.file_utils import is_video

class TaskWorker(QThread):
    progress = pyqtSignal(int, int, str)
    task_finished = pyqtSignal(object, bool, str)
    failed = pyqtSignal(str)

    def __init__(self, tasks, output_dir, use_multithread=False, max_workers=4):
        super().__init__()
        self.tasks = tasks
        self.output_dir = output_dir
        self.use_multithread = use_multithread
        self.max_workers = max_workers
        self.results = []

    def run(self):
        try:
            if self.use_multithread:
                results = TaskManagerMT.execute_tasks_parallel(
                    self.tasks, self.output_dir, self.progress.emit,
                    self.max_workers, self.task_finished.emit
                )
            else:
                results = TaskManager.execute_tasks(
                    self.tasks, self.output_dir, self.progress.emit, self.task_finished.emit
                )
        except Exception as error:
            self.failed.emit(str(error).strip() or type(error).__name__)
            results = []
        self.results = results

class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()
        self.texts = []
        self.editing_text_index = 0
        self.media_files = []
        self.media_output_dirs = {}
        self.music_bindings = MusicBindings()
        self.output_dir = str(Path.home() / "Desktop")
        self.naming_preferences = NamingPreferences()
        naming_error = ''
        try:
            self.naming_rule = self.naming_preferences.load()
        except (ValueError, TypeError) as error:
            self.naming_rule = NamingRule()
            naming_error = f'命名配置无法读取，已使用默认规则：{error}'
        self.task_mode = TaskMode.SINGLE_COPY
        self.text_style = None
        self.text_position = (50, 50)
        self.use_multithread = False
        self.max_workers = 4
        self.running = False
        self.active_task_indices = {}
        self.run_error = ""
        self.run_failures = []
        self.run_successes = 0
        self.active_output_dirs = []
        self.text_image_mode = False
        self.canvas_color = (255, 255, 255)
        self.init_ui()
        if naming_error:
            self.statusBar().showMessage(naming_error)

    def init_ui(self):
        self.setWindowTitle('CaptionForge · 配字工坊')
        self.setGeometry(100, 80, 1180, 820)
        self.setMinimumSize(880, 680)
        self.setStyleSheet(LIGHT_THEME)
        self.setAcceptDrops(True)

        central_widget = QWidget()
        central_widget.setObjectName('workspace')
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(6)

        left_panel = self.create_left_panel()
        self.left_panel = left_panel
        right_panel = self.create_right_panel()

        main_layout.addWidget(left_panel, 2)
        main_layout.addWidget(right_panel, 5)
        self.text_input.textChanged.connect(self.on_text_changed)
        self.check_input_validation()

    def create_left_panel(self):
        panel = QWidget()
        panel.setObjectName('sidebar')
        panel.setMinimumWidth(220)
        panel.setMaximumWidth(260)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)
        brand = QLabel("CaptionForge")
        brand.setObjectName('brand')
        layout.addWidget(brand)
        subtitle = QLabel("配字工坊 · 图片与视频批量配字")
        subtitle.setObjectName('muted')
        layout.addWidget(subtitle)

        mode_layout = QHBoxLayout()
        mode_layout.addWidget(QLabel("生成类型"))
        self.output_mode_combo = QComboBox()
        self.output_mode_combo.addItems(["图片/视频配字", "纯文字图片"])
        self.output_mode_combo.currentIndexChanged.connect(self.on_output_mode_change)
        mode_layout.addWidget(self.output_mode_combo, 1)
        layout.addLayout(mode_layout)

        canvas_layout = QHBoxLayout()
        self.canvas_ratio_combo = QComboBox()
        for label, size in (("1:1", (1080, 1080)), ("9:16", (1080, 1920)),
                            ("3:4", (1080, 1440)), ("4:3", (1440, 1080)),
                            ("16:9", (1920, 1080))):
            self.canvas_ratio_combo.addItem(label, size)
        self.canvas_ratio_combo.currentIndexChanged.connect(self.update_preview)
        self.canvas_color_btn = QPushButton("背景色")
        self.canvas_color_btn.setStyleSheet("background-color: #ffffff")
        self.canvas_color_btn.clicked.connect(self.select_canvas_color)
        self.canvas_ratio_combo.setEnabled(False)
        self.canvas_color_btn.setEnabled(False)
        canvas_layout.addWidget(self.canvas_ratio_combo, 1)
        canvas_layout.addWidget(self.canvas_color_btn)
        layout.addLayout(canvas_layout)

        heading = QHBoxLayout()
        title = QLabel("文案")
        title.setObjectName('sectionTitle')
        heading.addWidget(title)
        heading.addStretch()
        self.import_button = QToolButton()
        self.import_button.setText("导入文案")
        self.import_button.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.import_button)
        menu.addAction("从 TXT 文件导入", self.load_txt_file)
        menu.addAction("从 Excel 文件导入", self.load_excel_file)
        self.import_button.setMenu(menu)
        heading.addWidget(self.import_button)
        layout.addLayout(heading)

        self.text_input = QTextEdit()
        self.text_input.setPlaceholderText("写下你的文案…\n也可以导入 TXT 或 Excel 文件。")
        self.text_input.setMinimumHeight(90)
        self.text_input.setMaximumHeight(130)
        self.text_input.setAcceptRichText(False)
        self.text_input.document().setDocumentMargin(2)
        self.text_input.setTabChangesFocus(True)
        layout.addWidget(self.text_input)
        mode_layout = QHBoxLayout()
        mode_layout.addWidget(QLabel("匹配方式"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["单文复制", "单独对应", "随机对应"])
        self.mode_combo.currentIndexChanged.connect(self.on_mode_change)
        mode_layout.addWidget(self.mode_combo, 1)
        layout.addLayout(mode_layout)

        self.warning_label = QLabel("")
        self.warning_label.setObjectName('warning')
        self.warning_label.setWordWrap(True)
        self.warning_label.hide()
        layout.addWidget(self.warning_label)

        self.media_panel = self.create_media_panel()
        layout.addWidget(self.media_panel, 1)
        return panel

    def create_media_panel(self):
        panel = QWidget()
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        title = QLabel("素材库")
        title.setObjectName('sectionTitle')
        heading.addWidget(title)
        heading.addStretch()
        self.media_count_label = QLabel("0 个")
        self.media_count_label.setObjectName('countBadge')
        heading.addWidget(self.media_count_label)
        layout.addLayout(heading)
        hint = QLabel("拖入图片、视频或整个文件夹")
        hint.setObjectName('muted')
        layout.addWidget(hint)
        self.folder_mode_label = QLabel()
        self.folder_mode_label.setObjectName('muted')
        self.folder_mode_label.setWordWrap(True)
        self.folder_mode_label.hide()
        layout.addWidget(self.folder_mode_label)
        self.file_list = MediaList()
        self.file_list.setAcceptDrops(True)
        self.file_list.currentRowChanged.connect(self.update_preview)
        self.file_list.itemSelectionChanged.connect(self.check_input_validation)
        layout.addWidget(self.file_list, 1)

        btn_layout = QHBoxLayout()
        btn_add = QPushButton("添加素材")
        btn_add.clicked.connect(self.add_media_files)
        btn_folder = QPushButton("文件夹")
        btn_folder.clicked.connect(self.add_folder)
        btn_clear = QPushButton("清空")
        btn_clear.clicked.connect(self.clear_files)

        btn_layout.addWidget(btn_add)
        btn_layout.addWidget(btn_folder)
        btn_layout.addWidget(btn_clear)
        layout.addLayout(btn_layout)
        self.media_content = QWidget(panel)
        self.media_content.setLayout(layout)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.addWidget(self.media_content, 1)
        return panel

    def create_right_panel(self):
        panel = QWidget()
        panel.setObjectName('workbench')
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        heading = QHBoxLayout()
        title = QLabel("预览与配字")
        title.setObjectName('sectionTitle')
        heading.addWidget(title)
        heading.addStretch()
        hint = QLabel("按住文字，拖动位置")
        hint.setObjectName('muted')
        heading.addWidget(hint)
        layout.addLayout(heading)

        self.preview_editor = PreviewEditor()
        self.preview_editor.style_changed.connect(self.on_preview_style_changed)

        layout.addWidget(self.preview_editor, 1)

        self.music_panel = MusicPanel()
        self.music_panel.changed.connect(self.check_input_validation)
        layout.addWidget(self.music_panel)

        self.output_toggle = QToolButton()
        self.output_toggle.setText("输出设置与进度")
        self.output_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.output_toggle.setArrowType(Qt.RightArrow)
        self.output_toggle.setCheckable(True)
        self.output_toggle.setObjectName('disclosure')
        self.output_toggle.toggled.connect(self.toggle_output_settings)
        layout.addWidget(self.output_toggle)

        self.output_details = QScrollArea()
        self.output_details.setFrameShape(QFrame.NoFrame)
        self.output_details.setWidgetResizable(True)
        self.output_details.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.output_details.setFixedHeight(100)
        output_group = QWidget()
        output_group.setObjectName('outputDetails')
        output_layout = QVBoxLayout()
        output_layout.setContentsMargins(12, 10, 12, 12)
        self.refresh_btn = QPushButton("刷新预览")
        self.refresh_btn.clicked.connect(self.preview_editor.refresh_preview)
        output_layout.addWidget(self.refresh_btn, 0, Qt.AlignLeft)

        dir_layout = QHBoxLayout()
        self.output_dir_label = QLabel(self.output_dir)
        self.output_dir_label.setWordWrap(True)
        self.output_dir_label.setObjectName('muted')
        btn_select_dir = QPushButton("选择目录")
        btn_select_dir.clicked.connect(self.select_output_dir)
        dir_layout.addWidget(self.output_dir_label, 3)
        dir_layout.addWidget(btn_select_dir, 1)
        output_layout.addLayout(dir_layout)

        self.naming_btn = QPushButton()
        self.update_naming_button()
        self.naming_btn.clicked.connect(self.edit_naming)
        output_layout.addWidget(self.naming_btn, 0, Qt.AlignLeft)

        perf_layout = QHBoxLayout()
        self.mt_checkbox = QCheckBox("多线程加速")
        self.mt_checkbox.setChecked(self.use_multithread)
        self.mt_checkbox.stateChanged.connect(self.on_multithread_toggle)
        self.worker_spin = QSpinBox()
        self.worker_spin.setRange(2, 8)
        self.worker_spin.setValue(self.max_workers)
        self.worker_spin.valueChanged.connect(self.on_workers_change)
        perf_layout.addWidget(self.mt_checkbox)
        perf_layout.addWidget(QLabel("线程数:"))
        perf_layout.addWidget(self.worker_spin)
        output_layout.addLayout(perf_layout)

        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        output_layout.addWidget(QLabel("任务进度:"))
        output_layout.addWidget(self.progress_bar)

        self.btn_start = QPushButton("开始生成")
        self.btn_start.setObjectName('primaryButton')
        self.btn_start.clicked.connect(self.start_task)
        output_group.setLayout(output_layout)
        self.output_details.setWidget(output_group)
        layout.addWidget(self.output_details)
        self.output_details.hide()
        task_bar = QWidget()
        task_bar.setObjectName('taskBar')
        task_layout = QHBoxLayout(task_bar)
        task_layout.setContentsMargins(0, 6, 0, 0)
        self.task_summary = QLabel("添加文案与素材，准备开始")
        self.task_summary.setObjectName('muted')
        task_layout.addWidget(self.task_summary, 1)
        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["全部素材", "选中素材", "剩余素材"])
        self.scope_combo.setToolTip("Ctrl / Shift 多选；剩余包含未完成和失败素材")
        self.scope_combo.currentIndexChanged.connect(self.check_input_validation)
        task_layout.addWidget(self.scope_combo)
        task_layout.addWidget(self.btn_start)
        layout.addWidget(task_bar)
        return panel

    def toggle_output_settings(self, expanded):
        self.output_details.setVisible(expanded)
        self.output_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        for url in event.mimeData().urls():
            file_path = url.toLocalFile()
            self.process_dropped_file(file_path)

    def process_dropped_file(self, file_path):
        if self.running:
            return
        path = Path(file_path)

        if path.suffix.lower() == '.txt':
            self.load_txt_file_path(file_path)
        elif path.suffix.lower() in ['.xlsx', '.xls']:
            self.load_excel_file_path(file_path)
        elif path.is_dir():
            self.add_folder_path(file_path)
        else:
            self.media_files.append(file_path)
            self.file_list.add_media(file_path)

        self.check_input_validation()
        self.update_preview()

    def load_txt_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "选择TXT文件", "", "文本文件 (*.txt)")
        if file_path:
            self.load_txt_file_path(file_path)

    def load_txt_file_path(self, file_path):
        try:
            texts = InputHandler.parse_txt_file(file_path)
        except (OSError, UnicodeError) as error:
            QMessageBox.warning(self, "TXT导入失败", str(error))
            return
        self.set_loaded_texts(texts)
        self.check_input_validation()
        self.update_preview()

    def load_excel_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "选择Excel文件", "", "Excel文件 (*.xlsx *.xls)")
        if file_path:
            self.load_excel_file_path(file_path)

    def load_excel_file_path(self, file_path):
        try:
            data = InputHandler.parse_excel_file(file_path)
            self.set_loaded_texts([str(item[1]) for item in data])
            self.check_input_validation()
            self.update_preview()
        except Exception as e:
            QMessageBox.warning(self, "错误", f"Excel解析失败: {e}")

    def add_media_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择媒体文件", "",
            "媒体文件 (*.jpg *.jpeg *.png *.bmp *.webp *.mp4 *.avi *.mov *.mkv)"
        )
        for file_path in files:
            self.media_files.append(file_path)
            self.file_list.add_media(file_path)
        self.check_input_validation()
        self.update_preview()

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder:
            self.add_folder_path(folder)

    def add_folder_path(self, folder):
        try:
            files, recursive = InputHandler.parse_folder_with_mode(folder)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "文件夹导入失败", str(error))
            return
        start_index = len(self.media_files)
        self.media_files.extend(files)
        for index, f in enumerate(files, start_index):
            if recursive:
                self.media_output_dirs[index] = str(Path(f).parent / RECURSIVE_OUTPUT_FOLDER)
            self.file_list.add_media(f)
        if recursive and not files:
            QMessageBox.information(self, "未找到素材", "所选目录及其子目录中没有可处理的图片或视频（已跳过输出作品目录）")
        self.check_input_validation()
        self.update_preview()

    def clear_files(self):
        self.media_files.clear()
        self.media_output_dirs.clear()
        self.file_list.clear()
        self.check_input_validation()
        self.update_preview()

    def on_output_mode_change(self, index):
        self.text_image_mode = index == 1
        self.music_panel.setEnabled(not self.text_image_mode)
        self.media_content.setVisible(not self.text_image_mode)
        self.scope_combo.setEnabled(not self.text_image_mode)
        self.canvas_ratio_combo.setEnabled(self.text_image_mode)
        self.canvas_color_btn.setEnabled(self.text_image_mode)
        self.check_input_validation()
        self.update_preview()

    def select_canvas_color(self):
        color = QColorDialog.getColor(QColor(*self.canvas_color), self, "选择画布背景色")
        if color.isValid():
            self.canvas_color = (color.red(), color.green(), color.blue())
            self.canvas_color_btn.setStyleSheet(f"background-color: {color.name()}")
            self.update_preview()

    def set_loaded_texts(self, texts):
        self.texts = texts
        self.editing_text_index = 0
        self.text_input.blockSignals(True)
        self.text_input.setPlainText(texts[0] if texts else "")
        self.text_input.blockSignals(False)

    def on_text_changed(self):
        text = self.text_input.toPlainText()
        if len(self.texts) > 1 or self.editing_text_index > 0:
            self.texts.extend([""] * max(0, self.editing_text_index + 1 - len(self.texts)))
            self.texts[self.editing_text_index] = text.strip()
        else:
            self.texts = InputHandler.parse_single_text(text)
        self.check_input_validation()
        self.update_preview()

    def select_output_dir(self):
        directory = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if directory:
            self.output_dir = directory
            self.output_dir_label.setText(directory)

    def update_naming_button(self):
        mode = '自定义模板' if self.naming_rule.enabled else '默认规则'
        self.naming_btn.setText(f'文件命名：{mode}…')

    def edit_naming(self):
        item = self.file_list.currentItem()
        index = item.data(Qt.UserRole) if item is not None else 0
        media = '' if self.text_image_mode or not self.media_files else self.media_files[index]
        text = self.preview_editor.current_text
        dialog = NamingDialog(self.naming_rule, self.naming_preferences, media, text, self)
        if dialog.exec_() == NamingDialog.Accepted:
            self.naming_rule = dialog.rule
            self.update_naming_button()

    def on_mode_change(self, index):
        modes = [TaskMode.SINGLE_COPY, TaskMode.ONE_TO_ONE, TaskMode.RANDOM_MATCH]
        self.task_mode = modes[index]
        self.check_input_validation()
        self.update_preview()

    def target_indices(self):
        if self.text_image_mode:
            return list(range(len(self.texts)))
        scope = self.scope_combo.currentIndex()
        if scope == 0:
            return list(range(len(self.media_files)))
        items = (self.file_list.selectedItems() if scope == 1 else
                 [self.file_list.item(row) for row in range(self.file_list.count())
                  if self.file_list.item(row).data(Qt.UserRole + 1) != 'completed'])
        return sorted(item.data(Qt.UserRole) for item in items)

    def music_only_targets(self, targets):
        if (self.text_image_mode or self.texts or not self.music_panel.enabled.isChecked()
                or not self.music_panel.music_files()):
            return []
        return [index for index in targets if is_video(self.media_files[index])]

    def check_input_validation(self):
        if not hasattr(self, 'scope_combo'):
            return True
        text_count = len(self.texts)
        media_count = len(self.media_files)
        targets = self.target_indices()
        music_targets = self.music_only_targets(targets)
        task_count = len(targets)
        if self.text_image_mode:
            valid, message = (bool(text_count), "请输入文字或导入 TXT 文本" if not text_count else "")
        elif music_targets:
            task_count = len(music_targets)
            valid = True
            message = ('仅为视频添加音乐，已跳过无文案的图片' if task_count < len(targets) else '')
        elif not text_count:
            task_count = 0
            valid = False
            message = '请输入文案；仅视频配乐请启用并导入音乐'
        elif self.task_mode == TaskMode.ONE_TO_ONE:
            task_count = sum(index < text_count for index in targets)
            valid = bool(task_count)
            message = ("所选素材没有对应文案，请补充文案或更换匹配方式" if not valid else
                       f"⚠️ 部分素材没有对应文案，将生成{task_count}个文件"
                       if task_count < len(targets) else "")
        else:
            valid, message = validate_task_count(text_count, len(targets), self.task_mode.value)
        if self.text_image_mode and valid:
            texts_to_fit = self.texts[:1] if self.task_mode == TaskMode.SINGLE_COPY else self.texts
            size = self.canvas_ratio_combo.currentData()
            for text in texts_to_fit:
                _, fits = ImageProcessor.fit_text_style(size, text, self.preview_editor.current_style)
                if not fits:
                    valid = False
                    message = "文字过多，缩到最小字号仍无法放入画布，请减少文本或选择更大画布比例"
                    break
        self.warning_label.setText(message)
        self.warning_label.setVisible(bool(message))
        completed = sum(self.file_list.item(row).data(Qt.UserRole + 1) == 'completed'
                        for row in range(self.file_list.count()))
        self.media_count_label.setText(f"{media_count} 个")
        recursive_count = len(self.media_output_dirs)
        self.folder_mode_label.setText(f'子目录素材 {recursive_count} 个：保存至各素材所在目录/{RECURSIVE_OUTPUT_FOLDER}/')
        self.folder_mode_label.setVisible(bool(recursive_count) and not self.text_image_mode)
        if not self.running:
            self.task_summary.setText(f"待处理 {task_count} · 完成 {completed}/{media_count}")
        return valid

    def start_task(self):
        if self.running:
            return
        if self.text_image_mode and not self.check_input_validation():
            QMessageBox.warning(self, "文字超出画布", self.warning_label.text())
            return
        targets = self.target_indices()
        music_targets = self.music_only_targets(targets)
        if (not self.texts and not music_targets) or (not self.text_image_mode and not targets):
            QMessageBox.warning(self, "警告", "请提供文案；仅为视频配乐时，请启用并导入音乐，再选择要处理的视频")
            return
        self.text_style = self.preview_editor.current_style
        self.text_position = self.preview_editor.get_final_position()
        if self.text_image_mode:
            size = self.canvas_ratio_combo.currentData()
            tasks = TaskManager.create_text_tasks(
                self.texts, size, self.canvas_color, self.text_style, self.text_position,
                self.task_mode, self.preview_editor.current_text
            )
            indexed_tasks = list(enumerate(tasks))
        elif music_targets:
            tasks = TaskManager.create_tasks(
                [], [self.media_files[index] for index in music_targets], TaskMode.SINGLE_COPY,
                self.text_style, self.text_position
            )
            indexed_tasks = list(zip(music_targets, tasks))
        elif self.task_mode == TaskMode.ONE_TO_ONE:
            tasks = TaskManager.create_tasks(
                self.texts, self.media_files, self.task_mode, self.text_style, self.text_position
            )
            indexed_tasks = [(index, task) for index, task in enumerate(tasks) if index in targets]
        else:
            tasks = TaskManager.create_tasks(
                self.texts, [self.media_files[index] for index in targets], self.task_mode,
                self.text_style, self.text_position
            )
            indexed_tasks = list(zip(targets, tasks))
        tasks = [task for _, task in indexed_tasks]
        if (not music_targets and self.task_mode == TaskMode.ONE_TO_ONE
                and not any(index < len(self.texts) for index in targets)):
            QMessageBox.warning(self, "警告", "所选素材没有对应文案，请补充文案或更换匹配方式")
            return
        timestamp = datetime.now()
        try:
            music_rule = self.music_panel.settings()
            music_rule.validate()
            use_music = (not self.text_image_mode and music_rule.enabled
                         and any(is_video(task.media_path) for task in tasks))
            music_paths = (self.music_bindings.assign(
                self.media_files, self.music_panel.music_files(), music_rule.mode
            ) if use_music else {})
            for number, (index, task) in enumerate(indexed_tasks, 1):
                if index in music_paths:
                    task.music_path = music_paths[index]
                    task.original_volume = music_rule.original_volume / 100
                    task.music_volume = music_rule.music_volume / 100
                if self.naming_rule.enabled:
                    task.output_name = (
                        OutputHandler.generate_text_filename(number, task.text, self.naming_rule, timestamp)
                        if self.text_image_mode else
                        OutputHandler.generate_filename(task.media_path, task.text, number, self.naming_rule, timestamp)
                    )
                if not self.text_image_mode:
                    task.output_dir = self.media_output_dirs.get(index)
        except ValueError as error:
            QMessageBox.warning(self, "任务设置无效", str(error))
            return
        self.active_output_dirs = sorted({task.output_dir or self.output_dir for task in tasks})
        self.active_task_indices = {id(task): index for index, task in indexed_tasks}
        self.run_error = ""
        self.run_failures = []
        self.run_successes = 0
        self.set_running(True)
        self.task_summary.setText("正在生成…")
        self.progress_bar.setValue(0)
        self.worker = TaskWorker(tasks, self.output_dir, self.use_multithread, self.max_workers)
        self.worker.progress.connect(self.on_progress)
        self.worker.task_finished.connect(self.on_task_finished)
        self.worker.failed.connect(self.on_worker_failed)
        self.worker.finished.connect(self.on_worker_finished)
        self.worker.start()

    def set_running(self, running):
        self.running = running
        for control in (self.btn_start, self.scope_combo, self.left_panel,
                        self.preview_editor, self.output_details, self.music_panel):
            control.setEnabled(not running)
        self.music_panel.setEnabled(not running and not self.text_image_mode)
        self.setAcceptDrops(not running)

    def on_task_finished(self, task, success, detail):
        if success:
            self.run_successes += 1
        else:
            detail = detail.strip() or '处理失败（未返回具体错误）'
            self.run_failures.append((task.output_name, detail))
        index = self.active_task_indices.get(id(task))
        if index is not None and not self.text_image_mode:
            self.file_list.set_result(index, success, detail)

    def on_worker_failed(self, error):
        self.run_error = error

    def on_worker_finished(self):
        self.worker.wait()
        self.on_finished(self.worker.results)

    def closeEvent(self, event):
        worker = getattr(self, 'worker', None)
        if self.running or (isinstance(worker, QThread) and worker.isRunning()):
            QMessageBox.information(self, "任务进行中", "请等待当前任务完成后关闭窗口")
            event.ignore()
            return
        super().closeEvent(event)

    def on_preview_style_changed(self, style: TextStyle):
        self.text_style = style

    def on_multithread_toggle(self, state):
        self.use_multithread = (state == Qt.Checked)

    def on_workers_change(self, value):
        self.max_workers = value

    def update_preview(self, _row=None):
        editor = self.preview_editor
        if self.text_image_mode:
            text = self.texts[self.editing_text_index] if self.editing_text_index < len(self.texts) else ""
            size = self.canvas_ratio_combo.currentData()
            editor.load_text_canvas(size, self.canvas_color, text, editor.current_style)
            return
        if not self.media_files:
            editor.clear_preview()
            return
        item = self.file_list.currentItem()
        row = item.data(Qt.UserRole) if item is not None else 0
        text_index = row if self.task_mode == TaskMode.ONE_TO_ONE else 0
        text = self.texts[text_index] if text_index < len(self.texts) else ""
        if self.editing_text_index != text_index:
            self.text_input.blockSignals(True)
            self.text_input.setPlainText(text)
            self.text_input.blockSignals(False)
            self.editing_text_index = text_index
        media_path = self.media_files[row]
        if editor.current_media == media_path:
            editor.current_text = text
            editor.render_text_preview()
        else:
            editor.load_preview(media_path, text, editor.current_style)

    def on_progress(self, current, total, message):
        progress = int((current / total) * 100)
        self.progress_bar.setValue(progress)
        self.task_summary.setText(f"正在生成 {current}/{total} · {progress}%")

    def on_finished(self, results):
        self.set_running(False)
        self.progress_bar.setValue(100)
        self.check_input_validation()
        output_count = len({str(Path(path)).casefold() for path in results})
        failed_count = max(0, len(self.active_task_indices) - self.run_successes)
        self.task_summary.setText(f"成功 {self.run_successes} · 失败 {failed_count} · 输出 {output_count} 个")
        errors = [f'{name}: {" ".join(detail.split())[:500]}' for name, detail in self.run_failures[:3]]
        error_summary = '\n失败原因:\n' + '\n'.join(errors) if errors else ''
        if len(self.run_failures) > 3:
            error_summary += f'\n另有 {len(self.run_failures) - 3} 项失败，完整原因见素材提示'
        self.show_completion(
            f"任务结束\n成功任务: {self.run_successes}\n失败任务: {failed_count}\n实际输出文件数: {output_count}\n输出目录:\n"
            + '\n'.join(self.active_output_dirs or [self.output_dir])
            + error_summary
            + (f"\n错误: {self.run_error}" if self.run_error else "\n失败项可查看素材提示，并选择剩余素材重试"),
            '\n\n'.join(f'{name}\n{detail}' for name, detail in self.run_failures)
            + (f'\n\n{self.run_error}' if self.run_error else '')
        )

    def show_completion(self, message, details):
        if not details:
            QMessageBox.information(self, "完成", message)
            return
        dialog = QMessageBox(QMessageBox.Information, "完成", message, QMessageBox.Ok, self)
        dialog.setDetailedText(details)
        dialog.exec_()

def run():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())

if __name__ == '__main__':
    run()
