"""One owner for editable settings and their human-readable file."""
from dataclasses import dataclass, field
import configparser
import math
import os
from pathlib import Path
import tempfile
from .model import Target, scale

@dataclass
class Config:
    ppm: float = 0.0
    gain: float = 14
    sample_rate: int | None = None
    references: list[Target] = field(default_factory=list)
    carriers: list[Target] = field(default_factory=list)

    def validate(self, running=False):
        scale(self.ppm)
        if not math.isfinite(self.gain):
            raise ValueError('Gain must be finite')
        if self.sample_rate is not None and (type(self.sample_rate) is not int or self.sample_rate <= 0):
            raise ValueError('Sample rate must be a positive whole number of samples per second')
        for rows in (self.references, self.carriers):
            if len({t.hz for t in rows}) != len(rows):
                raise ValueError('Frequency already listed')
            if running and not rows:
                raise ValueError('Add reference and transmitter frequencies first')

    def add(self, group, mhz):
        target = Target.from_entry(mhz)
        rows = getattr(self, group)
        if target.hz in {t.hz for t in rows}:
            raise ValueError('Frequency already listed')
        rows.append(target)


def load(path):
    p = configparser.ConfigParser(allow_no_value=True, interpolation=None,
                                 delimiters=('=',), inline_comment_prefixes=('#', ';'))
    p.read_string(Path(path).read_text(encoding='utf-8-sig'))
    if p.defaults():
        raise ValueError('Put SDR settings in [SDR]')
    c = Config()
    for section in p.sections():
        if section == 'SDR':
            types = {'ppm': float, 'gain': float, 'sample_rate': int}
            for key, value in p.items(section):
                if key not in types or value is None:
                    raise ValueError('Unknown SDR setting: ' + key)
                setattr(c, key, types[key](value))
        elif section in ('REFERENCE CONTROLS', 'MODEM CARRIERS'):
            group = 'references' if section == 'REFERENCE CONTROLS' else 'carriers'
            for key, value in p.items(section):
                if value is not None:
                    raise ValueError('Use bare MHz frequencies')
                c.add(group, key)
        else:
            raise ValueError('Unknown section: ' + section)
    c.validate()
    return c


def save(path, config):
    config.validate()
    path = Path(path)
    lines = ['# Frequencies in MHz', '[SDR]', f'ppm = {config.ppm:g}', f'gain = {config.gain:g}']
    if config.sample_rate is not None:
        lines.append(f'sample_rate = {config.sample_rate}')
    for title, rows in [('REFERENCE CONTROLS', config.references), ('MODEM CARRIERS', config.carriers)]:
        lines += ['', '[' + title + ']'] + [f'{t.hz / 1e6:.7f}'.rstrip('0').rstrip('.') for t in rows]
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.calibration-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as out:
            out.write('\n'.join(lines) + '\n'); out.flush(); os.fsync(out.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
