from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QToolButton, QCheckBox, QComboBox,
    QLabel, QListWidget, QAbstractItemView, QPushButton, QSpinBox, QSlider,
    QFileDialog, QMessageBox,
)

from config.music_settings import AUDIO_FORMATS, MusicSettings, MusicPreferences
from core.music import validate_audio_file


class MusicPanel(QWidget):
    changed = pyqtSignal()

    def __init__(self, parent=None, preferences=None):
        super().__init__(parent)
        self.preferences = preferences if preferences is not None else MusicPreferences()
        error_message = ''
        try:
            rule = self.preferences.load()
        except (ValueError, TypeError) as error:
            rule = MusicSettings()
            error_message = f'音乐配置无法读取，已使用默认值：{error}'
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        self.toggle = QToolButton()
        self.toggle.setText('背景音乐')
        self.toggle.setObjectName('disclosure')
        self.toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.set_expanded)
        header.addWidget(self.toggle)
        self.enabled = QCheckBox('启用（仅视频）')
        self.enabled.setChecked(rule.enabled)
        header.addWidget(self.enabled)
        header.addStretch()
        self.summary = QLabel()
        self.summary.setObjectName('muted')
        header.addWidget(self.summary)
        layout.addLayout(header)
        self.details = QWidget()
        body = QVBoxLayout(self.details)
        body.setContentsMargins(8, 0, 8, 0)
        row = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItem('一一对应', 'one_to_one')
        self.mode.addItem('随机', 'random')
        self.mode.setCurrentIndex(self.mode.findData(rule.mode))
        row.addWidget(QLabel('音乐匹配'))
        row.addWidget(self.mode)
        for label, callback in (('导入音乐', self.import_files), ('文件夹', self.import_folder),
                                ('移除', self.remove_selected), ('清空', self.clear_files)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            row.addWidget(button)
        row.addStretch()
        body.addLayout(row)
        self.files = QListWidget()
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.files.setMinimumHeight(42)
        self.files.setMaximumHeight(74)
        body.addWidget(self.files)
        volumes = QHBoxLayout()
        self.original_volume = self.add_volume(volumes, '原声', rule.original_volume)
        self.music_volume = self.add_volume(volumes, '音乐', rule.music_volume)
        body.addLayout(volumes)
        hint = QLabel('音乐按列表顺序对应视频；单首可复用。短音乐循环、长音乐截断。预览为静态画面，配乐在导出时生效。')
        hint.setWordWrap(True)
        hint.setObjectName('muted')
        body.addWidget(hint)
        layout.addWidget(self.details)
        self.status = QLabel(error_message)
        self.status.setWordWrap(True)
        self.status.setObjectName('warning')
        self.status.setVisible(bool(error_message))
        layout.addWidget(self.status)
        for signal in (self.enabled.toggled, self.mode.currentIndexChanged,
                       self.original_volume.valueChanged, self.music_volume.valueChanged):
            signal.connect(self.settings_changed)
        self.set_expanded(rule.enabled)
        self.toggle.setChecked(rule.enabled)
        self.update_summary()

    def add_volume(self, layout, label, value):
        layout.addWidget(QLabel(label))
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(value)
        spin = QSpinBox()
        spin.setRange(0, 100)
        spin.setSuffix('%')
        spin.setValue(value)
        slider.valueChanged.connect(spin.setValue)
        spin.valueChanged.connect(slider.setValue)
        layout.addWidget(slider, 1)
        layout.addWidget(spin)
        return spin

    def set_expanded(self, expanded):
        self.details.setVisible(expanded)
        self.toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)

    def settings(self):
        return MusicSettings(self.enabled.isChecked(), self.mode.currentData(),
                             self.original_volume.value(), self.music_volume.value())

    def settings_changed(self):
        try:
            self.preferences.save(self.settings())
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            self.status.show()
        else:
            self.status.hide()
        if self.enabled.isChecked():
            self.toggle.setChecked(True)
        self.update_summary()
        self.changed.emit()

    def music_files(self):
        return [self.files.item(index).data(Qt.UserRole) for index in range(self.files.count())]

    def update_summary(self):
        self.summary.setText(f'{self.files.count()} 首 · ' + ('已启用' if self.enabled.isChecked() else '未启用'))

    def import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, '导入背景音乐', '',
                                                '音乐文件 (*.mp3 *.wav *.m4a *.aac *.flac)')
        self.add_files(paths)

    def import_folder(self):
        folder = QFileDialog.getExistingDirectory(self, '选择音乐文件夹')
        if not folder:
            return
        try:
            paths = sorted((str(path) for path in Path(folder).iterdir()
                            if path.is_file() and path.suffix.lower() in AUDIO_FORMATS), key=str.casefold)
        except OSError as error:
            QMessageBox.warning(self, '音乐导入失败', str(error))
            return
        if not paths:
            QMessageBox.information(self, '未找到音乐', '所选文件夹中没有支持的音乐文件')
            return
        self.add_files(paths)

    def add_files(self, paths):
        known = {str(Path(path).resolve()).casefold() for path in self.music_files()}
        failures = []
        for path in paths:
            path = str(Path(path).resolve())
            if path.casefold() in known:
                continue
            try:
                duration = validate_audio_file(path)
            except ValueError as error:
                failures.append(str(error))
                continue
            self.files.addItem(f'{self.files.count() + 1}. {Path(path).name} · {duration:.1f}s')
            item = self.files.item(self.files.count() - 1)
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            known.add(path.casefold())
        self.update_summary()
        self.changed.emit()
        if failures:
            QMessageBox.warning(self, '部分音乐导入失败', '\n'.join(failures[:5])
                                + (f'\n共 {len(failures)} 个失败文件' if len(failures) > 5 else ''))

    def remove_selected(self):
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))
        for index in range(self.files.count()):
            item = self.files.item(index)
            item.setText(f'{index + 1}. {item.text().split(". ", 1)[1]}')
        self.update_summary()
        self.changed.emit()

    def clear_files(self):
        self.files.clear()
        self.update_summary()
        self.changed.emit()
