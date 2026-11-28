"""Hi-res requests and bounded drift detail; no native UI or device access."""
from collections import deque
import math
import threading


class Control:
    def __init__(self):
        self.lock = threading.Lock()
        self.center = None
        self.current_center = None
        self.requested = False
        self.revision = 0

    def request(self):
        with self.lock:
            if self.current_center is None:return False
            self.center, self.requested = self.current_center, True
            self.revision += 1
            return True

    def tune(self, device, center):
        """Serialize tuning with Hold so a pending request cannot hop bands."""
        with self.lock:
            if self.requested:return False
            device.tune(center)
            self.current_center = center
            return True

    def reset(self):
        with self.lock:
            self.requested = False
            self.current_center = self.center = None
            self.revision += 1

    def tuned_center(self):
        with self.lock:return self.current_center

    def release(self):
        with self.lock:
            self.requested = False
            self.revision += 1

    def get(self):
        return self.state()[:2]

    def state(self):
        with self.lock:
            return self.requested, self.center, self.revision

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

    def begin(self, center, rate, keys, correction):
        with self.lock:
            self.generation += 1
            self.meta = {'active': True, 'center_hz': center, 'sample_rate': rate,
                         'correction_status': correction, 'updates_per_second': 0.0,
                         'window_seconds': 1.0}
            self.series = {key: deque(maxlen=9000) for key in keys}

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

    def snapshot(self):
        with self.lock:
            return self.generation, dict(self.meta), {key:tuple(points) for key,points in self.series.items()}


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
