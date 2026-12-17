from pathlib import Path
import os
import ntpath
from config.settings import IMAGE_FORMATS, VIDEO_FORMATS


def _is_remote_drive(root: str) -> bool:
    from ctypes import windll
    return windll.kernel32.GetDriveTypeW(root) == 4


def is_network_path(path: str) -> bool:
    """识别 UNC 路径和 Windows 映射网络盘。"""
    normalized = os.fspath(path).replace('/', '\\')
    if normalized.upper().startswith('\\\\?\\UNC\\'):
        return True
    if normalized.startswith('\\\\?\\'):
        normalized = normalized[4:]
    if normalized.startswith('\\\\'):
        return True
    if os.name != 'nt':
        return False
    drive = ntpath.splitdrive(os.path.abspath(normalized))[0]
    return bool(drive) and _is_remote_drive(drive + '\\')

def is_image(file_path: str) -> bool:
    return Path(file_path).suffix.lower() in IMAGE_FORMATS

def is_video(file_path: str) -> bool:
    return Path(file_path).suffix.lower() in VIDEO_FORMATS


def _raise_scan_error(error):
    raise error

def scan_folder(folder_path: str, recursive=False, excluded_dirs=()) -> dict[str, list[str]]:
    """扫描文件夹，分类图片和视频"""
    folder = Path(folder_path)
    if recursive:
        excluded = {name.casefold() for name in excluded_dirs}
        files = []
        for root, directories, names in os.walk(folder, onerror=_raise_scan_error):
            directories[:] = sorted(name for name in directories
                                    if name.casefold() not in excluded
                                    and not (Path(root) / name).is_symlink())
            files.extend(Path(root) / name for name in sorted(names))
    else:
        files = sorted(folder.iterdir())
    images = [str(f) for f in files if f.is_file() and is_image(str(f))]
    videos = [str(f) for f in files if f.is_file() and is_video(str(f))]
    return {'images': images, 'videos': videos}

def validate_path(path: str) -> bool:
    return Path(path).exists()

def get_file_extension(file_path: str) -> str:
    return Path(file_path).suffix
