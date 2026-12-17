from dataclasses import asdict, dataclass
import json


AUDIO_FORMATS = ('.mp3', '.wav', '.m4a', '.aac', '.flac')


@dataclass
class MusicSettings:
    enabled: bool = False
    mode: str = 'one_to_one'
    original_volume: int = 100
    music_volume: int = 20

    def validate(self):
        if type(self.enabled) is not bool or self.mode not in ('one_to_one', 'random'):
            raise ValueError('背景音乐设置无效')
        for value in (self.original_volume, self.music_volume):
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError('音量必须为 0–100%')


class MusicPreferences:
    def __init__(self, settings=None):
        from PyQt5.QtCore import QSettings
        self.settings = settings if settings is not None else QSettings('CaptionForge', 'BackgroundMusic')

    def load(self):
        rule = MusicSettings(**json.loads(self.settings.value('rule', '{}')))
        rule.validate()
        return rule

    def save(self, rule):
        from PyQt5.QtCore import QSettings
        rule.validate()
        self.settings.setValue('rule', json.dumps(asdict(rule)))
        self.settings.sync()
        if self.settings.status() != QSettings.NoError:
            raise OSError('无法保存背景音乐设置，请检查用户配置目录权限')
