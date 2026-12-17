from dataclasses import asdict, dataclass
import json
from string import Formatter


@dataclass
class NamingRule:
    enabled: bool = False
    template: str = '{prefix}{name}_{text}{suffix}'
    prefix: str = ''
    suffix: str = ''
    name_length: int = 80
    text_length: int = 12
    start_index: int = 1
    index_width: int = 0
    date_format: str = '%Y%m%d'

    def validate(self):
        if type(self.enabled) is not bool:
            raise ValueError('命名开关无效')
        for field in ('template', 'prefix', 'suffix', 'date_format'):
            if not isinstance(getattr(self, field), str):
                raise ValueError(f'命名参数无效：{field}')
        for field, upper in (('name_length', 200), ('text_length', 200),
                             ('start_index', 999999999), ('index_width', 12)):
            value = getattr(self, field)
            if type(value) is not int or not 0 <= value <= upper:
                raise ValueError(f'命名参数无效：{field}')
        if not self.template.strip():
            raise ValueError('请输入命名模板')
        allowed = {'name', 'text', 'index', 'date', 'prefix', 'suffix'}
        for _, field, spec, conversion in Formatter().parse(self.template):
            if field is not None and (field not in allowed or spec or conversion):
                raise ValueError('仅支持 {name}、{text}、{index}、{date}、{prefix}、{suffix}')


class NamingPreferences:
    def __init__(self, settings=None):
        from PyQt5.QtCore import QSettings
        self.settings = settings if settings is not None else QSettings('CaptionForge', 'OutputNaming')

    def load(self):
        rule = NamingRule(**json.loads(self.settings.value('rule', '{}')))
        rule.validate()
        return rule

    def save(self, rule):
        from PyQt5.QtCore import QSettings
        rule.validate()
        self.settings.setValue('rule', json.dumps(asdict(rule), ensure_ascii=False))
        self.settings.sync()
        if self.settings.status() != QSettings.NoError:
            raise OSError('无法保存命名设置，请检查用户配置目录权限')
