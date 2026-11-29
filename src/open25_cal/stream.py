"""Bounded continuous channel acquisition, separate from frequency estimation."""
from fractions import Fraction
import math
import threading
import time
import numpy as np
from scipy import signal


def samples(device, seconds: float, stop=None) -> np.ndarray:
    """Read whole contiguous callbacks, retaining the final block's suffix."""
    remaining=math.ceil(seconds*device.sample_rate);pieces=[]
    while remaining>0:
        if stop is not None and stop.is_set():raise InterruptedError
        block=device.read();pieces.append(block);remaining-=len(block)
    return np.concatenate(pieces)


class Resampler:
    """Causal FIR state at an exact rational sample-rate ratio."""
    def __init__(self, up, down, taps):
        self.up, self.down, self.taps = up, down, taps
        # A multiple of down makes each processed prefix start at the same
        # polyphase position. Retain all FIR state, including startup zeros.
        self.keep = math.ceil((len(taps) - 1) / up / down) * down
        self.tail = np.zeros(self.keep, np.complex64)
        self.pending = np.empty(0, np.complex64)

    def feed(self, iq):
        data = np.concatenate((self.pending, iq))
        count = len(data) // self.down * self.down
        self.pending = data[count:].copy()
        if not count:
            return np.empty(0, np.complex64)
        data = np.concatenate((self.tail, data[:count]))
        result = signal.upfirdn(self.taps, data, self.up, self.down)
        start = self.keep * self.up // self.down
        output = result[start:start + count * self.up // self.down].astype(np.complex64)
        if self.keep:
            self.tail = data[-self.keep:].copy()
        return output


class Channel:
    """Continuous mixer and staged antialias decimation to 48 kHz."""
    def __init__(self, rate, offset, output_rate=48000):
        self.step = float(offset) / rate
        self.phase = 0.0
        self.oscillator = np.exp(-2j * np.pi * self.step * np.arange(4096)).astype(np.complex64)
        self.stages = []
        while rate / 5 >= output_rate:
            self.stages.append(Resampler(1, 5, signal.firwin(41, .8 / 5).astype(np.float32)))
            rate /= 5
        ratio = Fraction(output_rate / rate).limit_denominator(10000)
        up, down = ratio.numerator, ratio.denominator
        if abs(rate * up / down - output_rate) > .01:
            raise ValueError('Cannot channelize this sample rate')
        factor = max(up, down)
        taps = signal.firwin(20 * factor + 1, 1 / factor).astype(np.float32) * up if factor > 1 else np.ones(1, np.float32)
        self.stages.append(Resampler(up, down, taps))

    def feed(self, iq):
        # Reuse a short oscillator tile. Only the phase of each tile needs an
        # exponential; this matters when six channels share a 10 MSPS stream.
        count = math.ceil(len(iq) / len(self.oscillator))
        phase = self.phase + self.step * len(self.oscillator) * np.arange(count)
        rotations = np.exp(-2j * np.pi * phase).astype(np.complex64)
        oscillator = (rotations[:, None] * self.oscillator).reshape(-1)[:len(iq)]
        mixed = iq * oscillator
        self.phase = (self.phase + self.step * len(iq)) % 1
        for stage in self.stages:
            mixed = stage.feed(mixed)
        return mixed


class Bank:
    """Keep draining the SDR while the estimator works on the latest window.

    At most one second of 48 kHz IQ per channel is retained. Slow estimation
    skips obsolete windows; native dropped samples remain fatal, never hidden.
    """
    def __init__(self, device, offsets, clock=time.monotonic):
        self.device, self.clock = device, clock
        # Decimate the occupied band once before splitting it into channels.
        # Six narrow channels need not each filter all ten million samples.
        midpoint=(min(offsets.values())+max(offsets.values()))/2
        factor=next((n for n in range(5,1,-1)
                     if all(abs(v-midpoint)<=min(.4*device.sample_rate/n,device.sample_rate/n/2-11001)
                            for v in offsets.values())),1)
        self.processing_rate=device.sample_rate/factor
        self.common=Channel(device.sample_rate,midpoint,self.processing_rate) if factor>1 else None
        self.channels = {key: Channel(self.processing_rate, offset-(midpoint if self.common else 0)) for key, offset in offsets.items()}
        self.buffers = {key: np.empty(0, np.complex64) for key in offsets}
        self.condition = threading.Condition()
        self.done = threading.Event()
        self.error = None
        self.count = 0
        self.position = 0
        self.origin = None
        self.thread = threading.Thread(target=self._read, name='SDR channels', daemon=True)

    def _channelize(self, block):
        if self.common is not None:block=self.common.feed(block)
        return {key:channel.feed(block) for key,channel in self.channels.items()}

    def _read(self):
        try:
            while not self.done.is_set():
                block = samples(self.device, .1)
                if self.origin is None:
                    self.origin = self.clock() - len(block) / self.device.sample_rate
                output = self._channelize(block)
                with self.condition:
                    for key, data in output.items():
                        self.buffers[key] = np.concatenate((self.buffers[key], data))[-48000:]
                    self.count += len(block)
                    self.position += len(next(iter(output.values())))
                    self.condition.notify_all()
        except Exception as error:
            with self.condition:
                self.error = error
                self.condition.notify_all()

    def __enter__(self):
        self.thread.start()
        return self

    def latest(self, previous, stop):
        with self.condition:
            while not stop.is_set() and not self.done.is_set():
                if self.error is not None:
                    raise self.error
                if (self.count > previous and
                        all(len(x) >= 48000 for x in self.buffers.values())):
                    stamp = min(self.clock(), self.origin + self.count / self.device.sample_rate)
                    return self.count, stamp, {key: x.copy() for key, x in self.buffers.items()}, self.position
                self.condition.wait(.05)
        return None

    def __exit__(self, *args):
        self.done.set()
        self.thread.join(4)
        if self.thread.is_alive():
            raise RuntimeError('Receiver reader did not stop')
        if self.error is not None and args[0] is None:
            raise self.error
