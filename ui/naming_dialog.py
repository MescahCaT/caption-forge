from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
    QLineEdit, QSpinBox, QVBoxLayout, QMessageBox,
)

from config.output_naming import NamingRule
from core.output_handler import OutputHandler


class NamingDialog(QDialog):
    def __init__(self, rule, preferences, media_path='', text='', parent=None):
        super().__init__(parent)
        self.setWindowTitle('文件命名设置')
        self.setMinimumWidth(540)
        self.preferences = preferences
        self.media_path = media_path
        self.sample_text = text or '示例文案'
        self.rule = rule
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox('使用自定义命名（关闭时沿用原规则）')
        self.enabled.setChecked(rule.enabled)
        layout.addWidget(self.enabled)
        self.fields = {}
        form = QFormLayout()
        self.template = QComboBox()
        self.template.setEditable(True)
        self.template.addItems([
            '{prefix}{name}_{text}{suffix}',
            '{prefix}{index}{suffix}',
            '{prefix}{date}_{index}_{name}{suffix}',
            '{prefix}{text}_{index}{suffix}',
        ])
        self.template.setCurrentText(rule.template)
        form.addRow('文件名模板', self.template)
        for field, title in (('prefix', '前缀'), ('suffix', '后缀'), ('date_format', '日期格式')):
            control = QLineEdit(getattr(rule, field))
            self.fields[field] = control
            form.addRow(title, control)
        for field, title, maximum in (
            ('name_length', '素材名最多字符', 200), ('text_length', '文案最多字符', 200),
            ('start_index', '起始编号', 999999999), ('index_width', '编号位数（0 不补零）', 12),
        ):
            control = QSpinBox()
            control.setRange(0, maximum)
            control.setValue(getattr(rule, field))
            self.fields[field] = control
            form.addRow(title, control)
        layout.addLayout(form)
        hint = QLabel(
            '{name} 素材名 · {text} 文案 · {index} 编号 · {date} 日期\n'
            '{prefix} 前缀 · {suffix} 后缀；删除占位符即可不使用该项。\n'
            '日期格式：%Y 年、%m 月、%d 日、%H 时、%M 分、%S 秒。\n'
            '截断长度 0 表示不包含该内容。编号按本次生成顺序递增，每批重置；\n'
            '纯文字的素材名为 text。扩展名自动添加，同名文件自动追加序号。'
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText('保存')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.enabled.toggled.connect(self.update_preview)
        self.template.editTextChanged.connect(self.update_preview)
        for control in self.fields.values():
            signal = control.valueChanged if isinstance(control, QSpinBox) else control.textChanged
            signal.connect(self.update_preview)
        self.update_preview()

    def current_rule(self):
        values = {field: control.value() if isinstance(control, QSpinBox) else control.text()
                  for field, control in self.fields.items()}
        return NamingRule(enabled=self.enabled.isChecked(), template=self.template.currentText(), **values)

    def sample_filename(self, rule):
        if self.media_path:
            return OutputHandler.generate_filename(self.media_path, self.sample_text, naming=rule)
        return OutputHandler.generate_text_filename(1, self.sample_text, rule)

    def update_preview(self, *_):
        try:
            name = self.sample_filename(self.current_rule())
            self.preview.setText('文件名预览：' + name)
        except ValueError as error:
            self.preview.setText('模板无效：' + str(error))

    def accept(self):
        try:
            rule = self.current_rule()
            rule.validate()
            self.sample_filename(rule)
            self.preferences.save(rule)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, '无法保存命名设置', str(error))
            return
        self.rule = rule
        super().accept()
