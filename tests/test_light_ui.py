import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image
from PyQt5.QtCore import QEvent, QPointF, QSettings, Qt, QThreadPool
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtWidgets import QApplication
from PyQt5.QtTest import QTest
from config.style_presets import StylePresets
from config.music_settings import MusicPreferences
from core.media_processor import ImageProcessor
from ui.main_window import MainWindow


class TestLightUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        settings = QSettings(str(Path(self.directory.name) / 'styles.ini'), QSettings.IniFormat)
        music_settings = QSettings(str(Path(self.directory.name) / 'music.ini'), QSettings.IniFormat)
        with patch('ui.preview_editor.StylePresets', return_value=StylePresets(settings)), \
                patch('ui.music_panel.MusicPreferences', return_value=MusicPreferences(music_settings)):
            self.window = MainWindow()
        self.editor = self.window.preview_editor

    def tearDown(self):
        if self.window is not None:
            self.window.file_list.clear()
        QThreadPool.globalInstance().waitForDone(3000)
        self.app.processEvents()
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
        self.app.processEvents()
        self.directory.cleanup()

    def test_more_styles_toggle_preserves_settings(self):
        self.window.show()
        self.app.processEvents()
        self.assertTrue(self.editor.advanced_styles.isHidden())
        self.assertFalse(self.editor.advanced_toggle.isChecked())
        self.editor.advanced_toggle.click()
        self.assertTrue(self.editor.advanced_styles.isVisible())
        self.assertEqual(self.editor.advanced_toggle.arrowType(), Qt.DownArrow)
        for control in (self.editor.line_spin, self.editor.char_spin,
                        self.editor.border_spin, self.editor.radius_spin):
            self.editor.advanced_styles.ensureWidgetVisible(control)
            self.app.processEvents()
            viewport = self.editor.advanced_styles.viewport()
            point = control.mapTo(viewport, control.rect().center())
            self.assertTrue(viewport.rect().contains(point))
        self.editor.radius_spin.setValue(27)
        self.editor.advanced_toggle.click()
        self.assertTrue(self.editor.advanced_styles.isHidden())
        self.assertEqual(self.editor.current_style.bg_radius, 27)
        self.assertTrue(self.window.btn_start.isVisible())
        self.window.output_toggle.click()
        for control in (self.window.refresh_btn, self.window.worker_spin, self.window.progress_bar):
            self.window.output_details.ensureWidgetVisible(control)
            self.app.processEvents()
            viewport = self.window.output_details.viewport()
            self.assertTrue(viewport.rect().contains(control.mapTo(viewport, control.rect().center())))

    def test_radius_and_outline_visible_and_sync_in_small_window(self):
        self.window.resize(900, 760)
        self.window.show()
        self.editor.advanced_toggle.click()
        self.app.processEvents()
        viewport = self.editor.advanced_styles.viewport()
        for control in (self.editor.radius_spin, self.editor.border_spin):
            point = control.mapTo(viewport, control.rect().center())
            self.assertTrue(viewport.rect().contains(point))
        for control in (self.editor.preset_combo, self.editor.save_preset_btn,
                        self.editor.update_preset_btn):
            self.assertTrue(self.editor.rect().contains(control.mapTo(self.editor, control.rect().bottomRight())))
        path = Path(self.directory.name) / 'sample.png'
        Image.new('RGB', (400, 300), (50, 60, 70)).save(path)
        self.window.process_dropped_file(str(path))
        self.window.text_input.setPlainText('Outline')
        self.editor.bg_check.setChecked(True)
        before = self.editor.canvas.pixmap().toImage()
        self.editor.radius_spin.setValue(30)
        self.editor.border_spin.setValue(5)
        self.assertEqual(self.editor.current_style.bg_radius, 30)
        self.assertEqual(self.editor.current_style.border_width, 5)
        self.assertEqual(self.editor.canvas.text_style, self.editor.current_style)
        self.assertNotEqual(before, self.editor.canvas.pixmap().toImage())

    def test_compact_controls_leave_preview_primary(self):
        self.window.resize(900, 760)
        self.window.show()
        self.app.processEvents()
        self.assertGreater(self.editor.scroll.height(), self.window.centralWidget().height() * .65)
        self.assertLessEqual(self.editor.save_preset_btn.height(), 30)
        self.assertLessEqual(self.window.btn_start.height(), 34)
        self.editor.advanced_toggle.click()
        self.app.processEvents()
        viewport = self.editor.advanced_styles.viewport()
        for control in (self.editor.radius_spin, self.editor.border_spin,
                        self.editor.line_spin, self.editor.char_spin):
            self.assertTrue(viewport.rect().contains(control.mapTo(viewport, control.rect().topLeft())))
            self.assertTrue(viewport.rect().contains(control.mapTo(viewport, control.rect().bottomRight())))
        self.assertGreater(self.editor.scroll.height(), self.window.centralWidget().height() * .5)

    def test_import_menu_preserves_txt_and_excel_workflows(self):
        actions = self.window.import_button.menu().actions()
        self.assertEqual(len(actions), 2)
        self.assertIn('TXT', actions[0].text())
        self.assertIn('Excel', actions[1].text())
        txt = Path(self.directory.name) / 'captions.txt'
        txt.write_text('First caption\n\nSecond caption', encoding='utf-8')
        with patch('ui.main_window.QFileDialog.getOpenFileName', return_value=(str(txt), '')):
            actions[0].trigger()
        self.assertEqual(self.window.texts, ['First caption', 'Second caption'])
        with patch('ui.main_window.QFileDialog.getOpenFileName', return_value=('captions.xlsx', '')), \
                patch('ui.main_window.InputHandler.parse_excel_file', return_value=[(None, 'Excel caption')]):
            actions[1].trigger()
        self.assertEqual(self.window.texts, ['Excel caption'])
        self.assertEqual(self.window.text_input.toPlainText(), 'Excel caption')

    def test_thumbnail_queue_and_count_clear_together(self):
        media = self.window.file_list
        self.assertEqual(self.window.media_count_label.text(), '0 个')
        for index in range(2):
            path = Path(self.directory.name) / f'{index}.png'
            Image.new('RGB', (90, 120), (10, 20, 30)).save(path)
            self.window.process_dropped_file(str(path))
        self.assertEqual(self.window.media_count_label.text(), '2 个')
        self.assertEqual(media.count(), 2)
        self.assertEqual(len(media.pending), 2)
        self.assertTrue(media.thumbnail_timer.isActive())
        initial_icon = media.item(0).icon().cacheKey()
        media.load_next_thumbnail()
        QThreadPool.globalInstance().waitForDone(3000)
        self.app.processEvents()
        self.assertNotEqual(media.item(0).icon().cacheKey(), initial_icon)
        self.assertEqual(len(media.pending), 1)
        self.assertTrue(media.item(0).toolTip().endswith('0.png'))
        self.window.clear_files()
        self.assertEqual(self.window.media_count_label.text(), '0 个')
        self.assertEqual(media.count(), 0)
        self.assertFalse(media.pending)
        self.assertFalse(media.thumbnail_timer.isActive())
        media.load_next_thumbnail()
        self.assertEqual(media.count(), 0)

    def test_viewport_fit_preserves_ratio_and_source_drag_coordinates(self):
        path = Path(self.directory.name) / 'portrait.png'
        Image.new('RGB', (1000, 1800), (50, 60, 70)).save(path)
        self.window.resize(900, 760)
        self.window.show()
        self.app.processEvents()
        self.window.process_dropped_file(str(path))
        self.window.text_input.setPlainText('Drag this')
        for expanded in (False, True):
            self.editor.advanced_toggle.setChecked(expanded)
            self.window.output_toggle.setChecked(expanded)
            self.app.processEvents()
            QTest.qWait(100)
            canvas = self.editor.canvas
            viewport = self.editor.scroll.viewport()
            pixmap = canvas.base_pixmap
            self.assertLessEqual(pixmap.width(), viewport.width() - 16)
            self.assertLessEqual(pixmap.height(), viewport.height() - 16)
            self.assertLessEqual(abs(pixmap.width() * 1800 - pixmap.height() * 1000), 1800)
            self.assertGreaterEqual(viewport.height(), 150)
        self.editor.advanced_toggle.setChecked(False)
        self.window.output_toggle.setChecked(False)
        self.app.processEvents()
        QTest.qWait(100)
        canvas = self.editor.canvas
        left, top, right, bottom = canvas.text_bounds
        rect = canvas.contentsRect()
        pixmap = canvas.base_pixmap
        start = QPointF(rect.x() + (rect.width() - pixmap.width()) / 2
                        + (left + right) / 2 * pixmap.width() / 1000,
                        rect.y() + (rect.height() - pixmap.height()) / 2
                        + (top + bottom) / 2 * pixmap.height() / 1800).toPoint()
        end = start + QPointF(12, 9).toPoint()
        for kind, point, button, buttons in (
            (QEvent.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton),
            (QEvent.MouseMove, end, Qt.NoButton, Qt.LeftButton),
            (QEvent.MouseButtonRelease, end, Qt.LeftButton, Qt.NoButton),
        ):
            QApplication.sendEvent(canvas, QMouseEvent(kind, QPointF(point), button, buttons, Qt.NoModifier))
        self.assertEqual(self.editor.get_final_position(),
                         (50 + round(12 * 1000 / pixmap.width()),
                          50 + round(9 * 1800 / pixmap.height())))

    def test_old_thumbnail_completion_after_clear_and_readd(self):
        path = Path(self.directory.name) / 'queued.png'
        Image.new('RGB', (90, 120), (40, 50, 60)).save(path)
        media = self.window.file_list
        with patch('ui.media_list.QThreadPool.globalInstance') as pool:
            media.add_media(path)
            media.load_next_thumbnail()
            old = pool.return_value.start.call_args.args[0]
            media.clear()
            media.add_media(path)
            replacement = media.item(0)
            placeholder = replacement.icon().cacheKey()
            old.run()
            self.assertIsNone(media.active_thumbnail)
            self.assertEqual(replacement.icon().cacheKey(), placeholder)
            media.load_next_thumbnail()
            current = pool.return_value.start.call_args.args[0]
            current.run()
            self.assertNotEqual(replacement.icon().cacheKey(), placeholder)
            self.assertFalse(media.pending)
            self.assertIsNone(media.active_thumbnail)
            media.add_media(path)
            media.load_next_thumbnail()
            closing = pool.return_value.start.call_args.args[0]
            self.window.close()
            self.window.deleteLater()
            QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            closing.run()
            self.window = None

    def test_load_renders_once_resize_coalesces_and_empty_fills_viewport(self):
        path = Path(self.directory.name) / 'large.png'
        Image.new('RGB', (1400, 1800), (10, 20, 30)).save(path)
        self.window.show()
        self.app.processEvents()
        self.window.text_input.setPlainText('One render')
        with patch('ui.preview_editor.ImageProcessor.render_text_overlay',
                   wraps=ImageProcessor.render_text_overlay) as render:
            self.window.process_dropped_file(str(path))
            self.assertEqual(render.call_count, 1)
        QTest.qWait(100)
        with patch('ui.preview_editor.ImageProcessor.render_text_overlay',
                   wraps=ImageProcessor.render_text_overlay) as render:
            for width in (1100, 1000, 900):
                self.window.resize(width, 760)
                self.app.processEvents()
            QTest.qWait(120)
            self.assertEqual(render.call_count, 1)
        self.window.clear_files()
        self.app.processEvents()
        self.assertFalse(self.editor.resize_timer.isActive())
        self.assertTrue(self.editor.canvas.wordWrap())
        self.assertEqual(self.editor.canvas.size(), self.editor.scroll.viewport().size())


if __name__ == '__main__':
    unittest.main()
