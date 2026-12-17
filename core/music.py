import math
import random
from pathlib import Path

import numpy as np
from moviepy import AudioClip, AudioFileClip, CompositeAudioClip, afx

from config.music_settings import AUDIO_FORMATS
from utils.file_utils import is_video


class MusicBindings:
    def __init__(self):
        self._key = None
        self._bindings = {}

    def assign(self, media_files, music_files, mode):
        """按完整素材列表绑定，执行范围和音量不参与缓存键。"""
        key = (tuple(media_files), tuple(music_files), mode)
        if key == self._key:
            return self._bindings.copy()
        if mode not in ('one_to_one', 'random'):
            raise ValueError('不支持的音乐匹配模式')
        indices = [index for index, path in enumerate(media_files) if is_video(path)]
        if indices and not music_files:
            raise ValueError('请先导入背景音乐，或关闭背景音乐开关')
        if mode == 'one_to_one' and 1 < len(music_files) < len(indices):
            raise ValueError(f'一一对应需要 {len(indices)} 首音乐，当前 {len(music_files)} 首；也可只保留一首供全部视频复用')
        assigned = []
        if len(music_files) == 1:
            assigned = list(music_files) * len(indices)
        elif mode == 'one_to_one':
            assigned = list(music_files[:len(indices)])
        else:
            while len(assigned) < len(indices):
                batch = list(music_files)
                random.shuffle(batch)
                assigned.extend(batch)
        self._key = key
        self._bindings = dict(zip(indices, assigned))
        return self._bindings.copy()


def validate_audio_file(path):
    """验证支持的音频文件，返回时长（秒）。"""
    if Path(path).suffix.lower() not in AUDIO_FORMATS or not Path(path).is_file():
        raise ValueError('音乐文件不存在或格式不支持')
    try:
        with AudioFileClip(str(path)) as audio:
            duration = audio.duration
            if duration is None or not math.isfinite(duration) or duration <= 0:
                raise ValueError('音乐时长无效')
            if not np.isfinite(audio.get_frame(0)).all():
                raise ValueError('音乐数据无效')
            return duration
    except Exception as error:
        raise ValueError(f'无法读取音乐：{Path(path).name}（{error}）') from error


def _safe_audio(clip):
    """按 reader 缓冲范围分组，避开 MoviePy 短音频跨缓冲读取问题。"""
    reader = getattr(clip, 'reader', None)
    if reader is None:
        return clip
    block_size = max(1, min(1024, reader.buffersize // 4))

    def frame(times):
        if np.isscalar(times):
            if not 0 <= times < clip.duration:
                return np.zeros(clip.nchannels)
            return clip.get_frame(min(times, (reader.n_frames - 1) / clip.fps))
        times = np.asarray(times)
        samples = np.zeros((len(times), clip.nchannels))
        valid = (times >= 0) & (times < clip.duration)
        indices = np.clip(np.round(times * clip.fps), 0, reader.n_frames - 1).astype(np.int64)
        blocks = indices // block_size
        for block in np.unique(blocks[valid]):
            positions = np.flatnonzero(valid & (blocks == block))
            ordered = positions[np.argsort(indices[positions])]
            samples[ordered] = clip.get_frame(indices[ordered] / clip.fps)
        return samples

    return AudioClip(frame, duration=clip.duration, fps=clip.fps)


def mix_video_audio(video, music_path, original_volume=1.0, music_volume=0.2, resources=None):
    """返回限峰混音；文件 reader 交给调用方 ExitStack 释放。"""
    if resources is None:
        raise ValueError('混音需要资源管理上下文')
    if any(not math.isfinite(value) or not 0 <= value <= 1
           for value in (original_volume, music_volume)):
        raise ValueError('音量必须在 0 到 1 之间')
    music = AudioFileClip(str(music_path))
    resources.callback(music.close)
    if music.duration is None or not math.isfinite(music.duration) or music.duration <= 0:
        raise ValueError('音乐时长无效')
    tracks = []
    if video.audio is not None and original_volume > 0:
        tracks.append(_safe_audio(video.audio).with_volume_scaled(original_volume))
    if music_volume > 0:
        fitted = _safe_audio(music).with_effects([afx.AudioLoop(duration=video.duration)])
        tracks.append(fitted.with_volume_scaled(music_volume))
    if not tracks:
        return None
    mixed = CompositeAudioClip(tracks).with_duration(video.duration)
    resources.callback(mixed.close)
    peak = 0.0
    for chunk in mixed.iter_chunks(chunksize=1024, logger=None):
        if not np.isfinite(chunk).all():
            raise ValueError('音频包含无效采样')
        if chunk.size:
            peak = max(peak, float(np.max(np.abs(chunk))))
    if not math.isfinite(peak):
        raise ValueError('音频包含无效采样')
    return mixed.with_volume_scaled(0.98 / peak) if peak > 0.98 else mixed
