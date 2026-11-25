"""CaptionForge 浅色工作台主题。"""

LIGHT_THEME = """
QMainWindow, QWidget#workspace { background: #f3f5f8; }
QWidget { color: #243247; font-family: 'Segoe UI', 'Microsoft YaHei UI'; font-size: 13px; }
QWidget#sidebar, QWidget#workbench { background: #ffffff; border: 1px solid #e0e6ef; border-radius: 12px; }
QLabel#brand { color: #182943; font-size: 19px; font-weight: 700; }
QLabel#sectionTitle { color: #182943; font-size: 15px; font-weight: 600; }
QLabel#muted, QLabel#previewInfo { color: #69788d; font-size: 12px; }
QLabel#countBadge { color: #315a9b; background: #edf3fd; border-radius: 9px; padding: 3px 9px; }
QLabel#warning { color: #925615; background: #fff7e9; border-radius: 6px; padding: 8px; }
QTextEdit { background: #f8fafc; border: 1px solid #e0e6ef; border-radius: 8px; padding: 6px; selection-background-color: #dce9ff; selection-color: #182943; }
QTextEdit:focus { border: 1px solid #3b76df; background: #ffffff; }
QPushButton, QToolButton { background: #ffffff; border: 1px solid #dbe2ec; border-radius: 6px; padding: 3px 8px; min-height: 18px; }
QPushButton:hover, QToolButton:hover { background: #f0f5fc; border-color: #b6c9e7; }
QPushButton:pressed, QToolButton:pressed { background: #e4edfb; }
QPushButton:checked { background: #e9f1ff; color: #205bc1; border-color: #a6c4f4; }
QPushButton:focus, QToolButton:focus { border: 1px solid #3b76df; }
QPushButton:disabled { color: #98a4b5; background: #f0f3f7; border-color: #e3e8ef; }
QPushButton#compactButton { padding: 3px 4px; }
QPushButton#primaryButton { background: #2866ce; border-color: #2866ce; color: #ffffff; font-weight: 600; padding: 5px 14px; min-width: 86px; }
QPushButton#primaryButton:hover { background: #2058b5; border-color: #2058b5; }
QPushButton#primaryButton:disabled { background: #a8bedf; border-color: #a8bedf; }
QToolButton#disclosure { background: transparent; border: 1px solid transparent; color: #53667f; text-align: left; padding: 3px 5px; }
QToolButton#disclosure:hover { background: #f1f5fb; }
QComboBox, QSpinBox { background: #ffffff; border: 1px solid #dbe2ec; border-radius: 6px; padding: 2px 6px; min-height: 20px; selection-background-color: #e9f1ff; selection-color: #205bc1; }
QComboBox:focus, QSpinBox:focus { border-color: #3b76df; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #ffffff; color: #243247; border: 1px solid #dbe2ec; selection-background-color: #e9f1ff; selection-color: #205bc1; outline: none; padding: 4px; }
QListWidget#mediaList { background: #ffffff; border: none; outline: none; padding: 0; }
QListWidget#mediaList::item { padding: 7px 5px; margin: 2px 0; border: 1px solid transparent; border-radius: 7px; }
QListWidget#mediaList::item:hover { background: #f3f6fb; }
QListWidget#mediaList::item:selected { background: #edf3ff; color: #205bc1; border: 1px solid #c5d8f6; }
QListWidget#mediaList::item:focus { border: 1px solid #3b76df; }
QWidget#styleToolbar, QWidget#advancedStyles { background: #f7f9fc; border-radius: 8px; }
QScrollArea#previewScroll { background: #e9edf3; border: none; border-radius: 9px; }
QWidget#previewViewport, QLabel#previewCanvas { background: #e9edf3; border: none; }
QWidget#outputDetails { background: #f7f9fc; border-radius: 8px; }
QWidget#taskBar { background: #ffffff; border-top: 1px solid #e6ebf2; }
QProgressBar { background: #e7edf5; border: none; border-radius: 4px; min-height: 8px; max-height: 8px; }
QProgressBar::chunk { background: #2866ce; border-radius: 4px; }
QSlider::groove:horizontal { background: #dfe6f0; height: 4px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #638fdc; border-radius: 2px; }
QSlider::handle:horizontal { background: #2866ce; border: 2px solid #ffffff; width: 12px; height: 12px; margin: -6px 0; border-radius: 8px; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 15px; height: 15px; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #bdc9d9; min-height: 30px; border-radius: 3px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QMenu { background: #ffffff; border: 1px solid #dbe2ec; padding: 5px; }
QMenu::item { padding: 8px 20px; border-radius: 4px; }
QMenu::item:selected { background: #e9f1ff; color: #205bc1; }
QToolTip { background: #243247; color: #ffffff; border: none; padding: 6px; }
"""
