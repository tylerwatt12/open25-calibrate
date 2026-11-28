"""Hi-res requests and bounded drift detail; no native UI or device access."""
from collections import deque
import math
import threading


class Control:
    def __init__(self):
        self.lock = threading.Lock()
        self.anchor = None
        self.requested = False
        self.revision = 0

    def request(self, anchor=None):
        with self.lock:
            self.anchor, self.requested = anchor, True
            self.revision += 1

    def release(self):
        with self.lock:
            self.requested = False
            self.revision += 1

    def get(self):
        return self.state()[:2]

    def state(self):
        with self.lock:
            return self.requested, self.anchor, self.revision

    def finish(self, revision):
        with self.lock:
            if self.revision == revision:
                self.requested = False


class Detail:
    def __init__(self):
        self.lock = threading.Lock()
        self.generation = 0
        self.meta = {'active': False}
        self.series = {}
        self.baselines = {}

    def begin(self, center, rate, keys, correction):
        with self.lock:
            self.generation += 1
            self.meta = {'active': True, 'center_hz': center, 'sample_rate': rate,
                         'correction_status': correction, 'updates_per_second': 0.0,
                         'window_seconds': 1.0}
            self.series = {key: deque(maxlen=9000) for key in keys}
            self.baselines = {}

    def update(self, **values):
        with self.lock:
            self.meta.update(values)

    def add(self, key, stamp, value):
        if not math.isfinite(stamp) or value is not None and not math.isfinite(value):
            raise ValueError('Drift points must be finite')
        with self.lock:
            points = self.series[key]
            if points and (stamp < points[-1][0] or stamp == points[-1][0] and value is not None):
                return
            points.append((stamp, value))
            if value is not None:
                self.baselines.setdefault(key, value)

    def snapshot(self, key=None):
        with self.lock:
            return (self.generation, dict(self.meta), list(self.series),
                    tuple(self.series.get(key, ())), self.baselines.get(key))


def average(points, seconds=.5):
    """A trailing time average; reset at a gap, never bridge missing signals."""
    window = deque()
    total = 0.0
    result = []
    for stamp, value in points:
        if value is None:
            window.clear(); total = 0.0
            result.append((stamp, None))
            continue
        while window and window[0][0] < stamp - seconds:
            total -= window.popleft()[1]
        window.append((stamp, value)); total += value
        result.append((stamp, total / len(window)))
    return result


def statistics(points, baseline=None):
    valid = [(t, v) for t, v in points if v is not None]
    if not valid:
        return None
    times, values = zip(*valid)
    mean_t = math.fsum(times) / len(times)
    mean_v = math.fsum(values) / len(values)
    denominator = math.fsum((t - mean_t) ** 2 for t in times)
    slope = math.fsum((t - mean_t) * (v - mean_v) for t, v in valid) / denominator if denominator else None
    return {'last': points[-1][1], 'minimum': min(values), 'maximum': max(values),
            'peak_to_peak': max(values) - min(values), 'mean': mean_v,
            'change': values[-1] - baseline if baseline is not None else None,
            'drift_per_minute': slope * 60 if slope is not None else None,
            'count': len(valid)}
