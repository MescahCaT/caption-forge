import unittest

from core.media_processor import ImageProcessor, _wrap_paragraph
from core.models import TextStyle


class TextFitTests(unittest.TestCase):
    def test_wraps_words_before_splitting_them(self):
        text = list('alpha beta')
        advances = {char: 10 for char in set(text)}
        emojis = {char: None for char in advances}

        lines = _wrap_paragraph(text, advances, emojis, 0, 60)

        self.assertEqual([''.join(line) for line in lines], ['alpha', 'beta'])

    def test_reduces_font_until_text_fits_canvas(self):
        style = TextStyle('', 72, (255, 255, 255))
        text = 'A long sentence that needs several wrapped lines. ' * 5

        fitted_style, fits = ImageProcessor.fit_text_style((500, 500), text, style)
        bounds = ImageProcessor.render_text_overlay(
            (500, 500), text, fitted_style, (0, 0)
        ).getchannel('A').getbbox()

        self.assertTrue(fits)
        self.assertLess(fitted_style.font_size, style.font_size)
        self.assertLessEqual(bounds[2] - bounds[0], 500 - 72)
        self.assertLessEqual(bounds[3] - bounds[1], 500 - 72)


if __name__ == '__main__':
    unittest.main()
