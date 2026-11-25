from pathlib import Path
import re
from core.text_processor import TextProcessor
from utils.file_utils import get_file_extension

class OutputHandler:

    @staticmethod
    def generate_text_filename(index: int, text: str) -> str:
        text_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', TextProcessor.strip_text_prefix(text, 20)).rstrip(' .')
        return f'text_{index:03d}_{text_prefix or "image"}.png'

    @staticmethod
    def generate_filename(media_path: str, text: str) -> str:
        """保留可读素材名，过滤 Windows 文件名禁用字符。"""
        media_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(media_path).stem)[:80].rstrip(' .') or 'media'
        text_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', TextProcessor.strip_text_prefix(text, 12)).rstrip(' .')
        ext = get_file_extension(media_path)

        if ext.lower() in ['.avi', '.mov', '.mkv']:
            ext = '.mp4'

        return f"{media_prefix}_{text_prefix}{ext}"

    @staticmethod
    def reserve_output_path(output_dir: Path, output_name: str) -> Path:
        """原子占用输出路径；已有文件自动追加序号。"""
        name = Path(output_name)
        counter = 1
        while True:
            suffix = f'_{counter}' if counter > 1 else ''
            destination = output_dir / f'{name.stem}{suffix}{name.suffix}'
            try:
                with destination.open('xb'):
                    pass
                return destination
            except FileExistsError:
                counter += 1

    @staticmethod
    def save_image(image, output_path: str):
        """保存图片"""
        image.save(output_path, quality=95)

    @staticmethod
    def create_output_directory(base_dir: str) -> Path:
        """创建输出目录"""
        output_dir = Path(base_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir
