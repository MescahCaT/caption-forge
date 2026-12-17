from pathlib import Path
from dataclasses import replace
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from PIL import Image, ImageDraw, ImageFont
import numpy as np
from moviepy import VideoFileClip, ImageClip, CompositeVideoClip
from core.models import TextStyle
from config.settings import VIDEO_CODEC, VIDEO_ENCODING_THREADS
from core.video_resources import VIDEO_PROCESSING_SLOT
from core.music import mix_video_audio
from utils.emoji_utils import emoji_image, split_graphemes
from utils.text_utils import is_cjk_char


def _wrap_paragraph(tokens, advances, emojis, spacing, area_width):
    lines = []
    line = []
    word = []
    spaces = []

    def measure(tokens):
        return sum(advances[token] for token in tokens) + max(0, len(tokens) - 1) * spacing

    def flush_word():
        nonlocal line
        if not word:
            return
        candidate = line + spaces + word
        if measure(candidate) <= area_width:
            line = candidate
        else:
            if line:
                lines.append(line)
                line = []
            for token in word:
                if line and measure(line + [token]) > area_width:
                    lines.append(line)
                    line = []
                line.append(token)
        word.clear()
        spaces.clear()

    for token in tokens:
        if token.isspace():
            flush_word()
            if line:
                spaces.append(token)
        elif is_cjk_char(token[0]) or emojis[token] is not None:
            flush_word()
            candidate = line + spaces + [token]
            if line and measure(candidate) > area_width:
                lines.append(line)
                line = [token]
            else:
                line = candidate
            spaces.clear()
        else:
            word.append(token)

    flush_word()
    if line:
        lines.append(line)
    return lines or [[]]

class ImageProcessor:

    @staticmethod
    def fit_text_style(size, text, style, min_font_size=10):
        low = min(min_font_size, style.font_size)
        high = style.font_size
        best_style = None
        margin = 36
        while low <= high:
            font_size = (low + high) // 2
            candidate = replace(style, font_size=font_size)
            bounds = ImageProcessor.render_text_overlay(size, text, candidate, (0, 0)).getchannel('A').getbbox()
            fits = (bounds is None or
                    (bounds[2] - bounds[0] <= size[0] - margin * 2 and
                     bounds[3] - bounds[1] <= size[1] - margin * 2))
            if fits:
                best_style = candidate
                low = font_size + 1
            else:
                high = font_size - 1
        if best_style is not None:
            return best_style, True
        return replace(style, font_size=min(min_font_size, style.font_size)), False

    @staticmethod
    def center_text_position(size, text, style):
        overlay = ImageProcessor.render_text_overlay(size, text, style, (0, 0))
        bounds = overlay.getchannel('A').getbbox()
        if bounds is None:
            return (0, 0)
        left, top, right, bottom = bounds
        return ((size[0] - right + left) // 2 - left,
                (size[1] - bottom + top) // 2 - top)

    @staticmethod
    def create_text_image(size, background, text, style, position):
        image = Image.new('RGB', size, background).convert('RGBA')
        overlay = ImageProcessor.render_text_overlay(size, text, style, position)
        return Image.alpha_composite(image, overlay).convert('RGB')

    @staticmethod
    def draw_text_on_image(
        image_path: str,
        text: str,
        style: TextStyle,
        position: tuple[int, int]
    ) -> Image.Image:
        """在图片上绘制文本"""
        with Image.open(image_path) as image:
            overlay = ImageProcessor.render_text_overlay(image.size, text, style, position)
            return Image.alpha_composite(image.convert('RGBA'), overlay).convert('RGB')

    @staticmethod
    def render_text_overlay(size, text, style, position):
        overlay = Image.new('RGBA', size, (0, 0, 0, 0))
        if not text:
            return overlay
        font_path = style.font_path if style.font_path and Path(style.font_path).exists() else "arial.ttf"
        try:
            font = ImageFont.truetype(font_path, style.font_size)
        except OSError:
            font = ImageFont.load_default(size=style.font_size)
        draw = ImageDraw.Draw(overlay)
        padding = max(8, (style.line_spacing + 1) // 2)
        x_base, y = position
        area_width = max(1, size[0] - 90)
        spacing = style.char_spacing
        paragraphs = [list(split_graphemes(paragraph)) for paragraph in text.split('\n')]
        tokens = {token for paragraph in paragraphs for token in paragraph}
        emojis = {token: emoji_image(token, style.font_size) for token in tokens}
        advances = {
            token: style.font_size if emojis[token] is not None else draw.textlength(token, font=font)
            for token in tokens
        }

        def measure(line):
            return sum(advances[token] for token in line) + max(0, len(line) - 1) * spacing

        lines = []
        for paragraph in paragraphs:
            lines.extend(_wrap_paragraph(paragraph, advances, emojis, spacing, area_width))
        ascent, descent = font.getmetrics()
        height = ascent + descent
        line_data = []
        for line in lines:
            width = measure(line)
            offset = area_width - width
            x = x_base + (offset / 2 if style.align == 'center' else offset if style.align == 'right' else 0)
            line_data.append((line, x, y, width))
            y += height + style.line_spacing
        if style.bg_color[3] > 0:
            for line, x, y, width in line_data:
                if ''.join(line).strip():
                    draw.rounded_rectangle(
                        (x - padding, y - padding, x + width + padding, y + height + padding),
                        radius=min(max(0, style.bg_radius), (width + padding * 2) / 2,
                                   (height + padding * 2) / 2),
                        fill=style.bg_color
                    )
        for line, x, y, _ in line_data:
            for char in line:
                if emojis[char] is not None:
                    overlay.alpha_composite(
                        emojis[char], (round(x), round(y + max(0, (height - style.font_size) / 2)))
                    )
                else:
                    draw.text(
                        (x, y), char, font=font, anchor='la', fill=style.color,
                        stroke_width=style.border_width + int(style.bold),
                        stroke_fill=style.border_color if style.border_width else style.color
                    )
                x += advances[char] + spacing
        return overlay

class VideoProcessor:

    @staticmethod
    def add_text_to_video(
        video_path: str,
        text: str,
        style: TextStyle,
        position: tuple[int, int],
        output_path: str,
        music_path: str | None = None,
        original_volume: float = 1.0,
        music_volume: float = 0.2
    ):
        """在视频上添加文本"""
        with VIDEO_PROCESSING_SLOT, TemporaryDirectory(prefix='captionforge-video-') as temporary:
            VideoProcessor._encode_video(video_path, text, style, position, output_path, temporary,
                                         music_path, original_volume, music_volume)

    @staticmethod
    def _encode_video(video_path, text, style, position, output_path, temporary,
                      music_path=None, original_volume=1.0, music_volume=0.2):
        with ExitStack() as resources:
            video = VideoFileClip(video_path)
            resources.callback(video.close)
            overlay = ImageProcessor.render_text_overlay(tuple(video.size), text, style, position)
            txt_clip = ImageClip(np.array(overlay), duration=video.duration)
            resources.callback(txt_clip.close)
            final = CompositeVideoClip([video, txt_clip])
            resources.callback(final.close)
            if music_path is not None:
                audio = mix_video_audio(video, music_path, original_volume, music_volume, resources)
                final = final.with_audio(audio)
                resources.callback(final.close)
            final.write_videofile(
                output_path, codec=VIDEO_CODEC, audio_codec='aac', logger=None,
                threads=VIDEO_ENCODING_THREADS,
                temp_audiofile=str(Path(temporary) / 'audio.m4a')
            )
