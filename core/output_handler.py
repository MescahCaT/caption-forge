from pathlib import Path
from datetime import datetime
import re
from shutil import copyfileobj
from tempfile import TemporaryFile
from threading import Lock
from PIL import Image
from config.settings import NETWORK_COPY_BUFFER_SIZE
from core.text_processor import TextProcessor
from utils.file_utils import get_file_extension, is_network_path


_NETWORK_WRITE_LOCK = Lock()

class OutputHandler:

    @staticmethod
    def generate_text_filename(index: int, text: str, naming=None, timestamp=None) -> str:
        if naming is not None and naming.enabled:
            return OutputHandler.generate_custom_filename('text', text, '.png', index, naming, timestamp)
        text_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', TextProcessor.strip_text_prefix(text, 20)).rstrip(' .')
        return f'text_{index:03d}_{text_prefix or "image"}.png'

    @staticmethod
    def generate_filename(media_path: str, text: str, index=1, naming=None, timestamp=None) -> str:
        """保留可读素材名，过滤 Windows 文件名禁用字符。"""
        media_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(media_path).stem)[:80].rstrip(' .') or 'media'
        text_prefix = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', TextProcessor.strip_text_prefix(text, 12)).rstrip(' .')
        ext = get_file_extension(media_path)

        if ext.lower() in ['.avi', '.mov', '.mkv']:
            ext = '.mp4'

        if naming is not None and naming.enabled:
            return OutputHandler.generate_custom_filename(
                Path(media_path).stem, text, ext, index, naming, timestamp
            )
        return f"{media_prefix}_{text_prefix}{ext}"

    @staticmethod
    def generate_custom_filename(name, text, extension, index, naming, timestamp=None):
        naming.validate()
        timestamp = timestamp or datetime.now()
        values = {
            'name': name[:naming.name_length],
            'text': TextProcessor.strip_text_prefix(text, naming.text_length),
            'index': str(naming.start_index + index - 1).zfill(naming.index_width),
            'date': timestamp.strftime(naming.date_format),
            'prefix': naming.prefix,
            'suffix': naming.suffix,
        }
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', naming.template.format(**values))
        stem = stem.encode('utf-16-le')[:400].decode('utf-16-le', errors='ignore').strip(' .')
        if not stem:
            raise ValueError('命名模板生成了空文件名，请添加文字或编号')
        if re.fullmatch(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³]',
                        stem.split('.')[0].rstrip(), re.IGNORECASE):
            stem = '_' + stem
        return stem + extension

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
    def cleanup_failed_output(output_file, error: Exception) -> str:
        detail = str(error).strip() or type(error).__name__
        if output_file is not None:
            try:
                output_file.unlink(missing_ok=True)
            except OSError as cleanup_error:
                detail += f'\n清理未完成文件失败 ({output_file}): {cleanup_error}'
        return detail

    @staticmethod
    def save_image(image, output_path: str):
        """保存图片"""
        if not is_network_path(output_path):
            image.save(output_path, quality=95)
            return
        image_format = Image.registered_extensions().get(Path(output_path).suffix.lower())
        if image_format is None:
            raise ValueError(f'未知图片扩展名: {Path(output_path).suffix}')
        # 先本地编码，再串行大块写入共享盘，避免多路 PNG 小块写入阻塞。
        with TemporaryFile() as encoded:
            image.save(encoded, format=image_format, quality=95)
            encoded.seek(0)
            with _NETWORK_WRITE_LOCK, open(output_path, 'wb') as destination:
                copyfileobj(encoded, destination, NETWORK_COPY_BUFFER_SIZE)

    @staticmethod
    def create_output_directory(base_dir: str) -> Path:
        """创建输出目录"""
        output_dir = Path(base_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir
