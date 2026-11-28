"""Receive-only RTL2832 API; RTL-SDR Blog's driver handles generic and V3/V4 units.

ABI: https://github.com/rtlsdrblog/rtl-sdr-blog/blob/master/include/rtl-sdr.h
No EEPROM, crystal, bias-tee or persistent PPM writes.
"""
from contextlib import contextmanager
import ctypes as C
import queue
import threading
import numpy as np
from .native import load

_Callback = C.CFUNCTYPE(None, C.POINTER(C.c_ubyte), C.c_uint32, C.c_void_p)

def _check(result, operation):
    if result != 0:
        raise RuntimeError(f'{operation}: RTL-SDR error {result}')

def _load(library=None):
    lib = load('rtlsdr.dll', library)
    signatures = {
        'get_device_count': ([], C.c_uint32),
        'get_device_usb_strings': ([C.c_uint32, C.c_char_p, C.c_char_p, C.c_char_p], C.c_int),
        'open': ([C.POINTER(C.c_void_p), C.c_uint32], C.c_int),
        'close': ([C.c_void_p], C.c_int),
        'set_sample_rate': ([C.c_void_p, C.c_uint32], C.c_int),
        'get_sample_rate': ([C.c_void_p], C.c_uint32),
        'get_freq_correction': ([C.c_void_p], C.c_int),
        'set_freq_correction': ([C.c_void_p, C.c_int], C.c_int),
        'get_tuner_gains': ([C.c_void_p, C.POINTER(C.c_int)], C.c_int),
        'set_tuner_gain_mode': ([C.c_void_p, C.c_int], C.c_int),
        'set_tuner_gain': ([C.c_void_p, C.c_int], C.c_int),
        'set_agc_mode': ([C.c_void_p, C.c_int], C.c_int),
        'set_center_freq': ([C.c_void_p, C.c_uint32], C.c_int),
        'reset_buffer': ([C.c_void_p], C.c_int),
        'read_async': ([C.c_void_p, _Callback, C.c_void_p, C.c_uint32, C.c_uint32], C.c_int),
        'cancel_async': ([C.c_void_p], C.c_int),
    }
    for name, (args, result) in signatures.items():
        fn = getattr(lib, 'rtlsdr_' + name); fn.argtypes, fn.restype = args, result
    return lib

def devices(library=None):
    lib = _load(library)
    result = []
    for index in range(lib.rtlsdr_get_device_count()):
        m, p, s = (C.create_string_buffer(256) for _ in range(3))
        _check(lib.rtlsdr_get_device_usb_strings(index, m, p, s), 'Read USB identity')
        identity = tuple(v.value.decode('utf-8', 'replace') for v in (m, p, s))
        result.append((index, identity))
    return result

def supports_sample_rate(rate):
    return type(rate) is int and (225001<=rate<=300000 or 900001<=rate<=2400000)

class RTLSDR:
    def __init__(self, index, identity, library=None, sample_rate=None, gain=14):
        self.index, self.identity, self.library = index, identity, library
        self.serial = identity[2]
        self.sample_rate = 2400000 if sample_rate is None else sample_rate
        if not supports_sample_rate(self.sample_rate):
            raise ValueError("RTL-SDR sample rate must be 225001–300000 or 900001–2400000 Hz")
        self.gain = gain
        self._device = C.c_void_p()
        self._thread = None
        self._error = None
        self._stop = threading.Event()

    def __enter__(self):
        self._lib = _load(self.library)
        if (self.index, self.identity) not in devices(self.library):
            raise RuntimeError('Receiver changed; Refresh and select it again')
        try:
            _check(self._lib.rtlsdr_open(C.byref(self._device), self.index), 'Open receiver')
            if not self._device.value:
                raise RuntimeError('Empty RTL-SDR handle')
            # Start from the uncorrected driver axis; live correction stays numerical.
            if self._lib.rtlsdr_get_freq_correction(self._device) != 0:
                _check(self._lib.rtlsdr_set_freq_correction(self._device, 0), 'Clear driver correction')
            _check(self._lib.rtlsdr_set_sample_rate(self._device, self.sample_rate), 'Set sample rate')
            self.sample_rate = self._lib.rtlsdr_get_sample_rate(self._device)
            if self.sample_rate <= 0:
                raise RuntimeError('Invalid RTL-SDR sample rate')
            n = self._lib.rtlsdr_get_tuner_gains(self._device, None)
            if not 0 < n < 1024:
                raise RuntimeError('No tuner gains')
            gains = (C.c_int * n)()
            if self._lib.rtlsdr_get_tuner_gains(self._device, gains) != n:
                raise RuntimeError('Tuner gains changed')
            chosen = min(gains, key=lambda g: abs(g - self.gain * 10))
            _check(self._lib.rtlsdr_set_tuner_gain_mode(self._device, 1), 'Set manual gain')
            _check(self._lib.rtlsdr_set_tuner_gain(self._device, chosen), 'Set tuner gain')
            _check(self._lib.rtlsdr_set_agc_mode(self._device, 0), 'Disable digital AGC')
            self.gain = chosen / 10
            return self
        except BaseException:
            self.close(); raise

    def __exit__(self, *args): self.close()

    def tune(self, center_hz):
        if self._thread is not None:
            raise RuntimeError('Stop before tuning')
        _check(self._lib.rtlsdr_set_center_freq(self._device, center_hz), 'Tune receiver')

    def _receive(self, pointer, length, context):
        if self._stop.is_set(): return
        try:
            if not pointer or length <= 0 or length % 2:
                raise RuntimeError('Invalid RTL-SDR IQ block')
            raw = np.ctypeslib.as_array(pointer, shape=(length,)).astype(np.float32)
            block = ((raw - 127.5) / 128).view(np.complex64)
            self._blocks.put_nowait(block)
        except Exception as error:
            self._error = RuntimeError('RTL-SDR sample queue overflow' if isinstance(error, queue.Full) else str(error))
            self._lib.rtlsdr_cancel_async(self._device)

    def start(self):
        if self._thread is not None: raise RuntimeError('Stream already running')
        self._blocks = queue.Queue(maxsize=32); self._error = None; self._stop.clear()
        self._callback = _Callback(self._receive)
        _check(self._lib.rtlsdr_reset_buffer(self._device), 'Reset receive buffer')
        def receive():
            result = self._lib.rtlsdr_read_async(self._device, self._callback, None, 0, 65536)
            if not self._stop.is_set() and self._error is None:
                self._error = RuntimeError(f'RTL-SDR stream ended ({result})')
        self._thread = threading.Thread(target=receive)
        self._thread.start()

    def read(self, timeout=3):
        if self._error: raise self._error
        try: block = self._blocks.get(timeout=timeout)
        except queue.Empty:
            raise self._error or RuntimeError('No RTL-SDR samples')
        if self._error: raise self._error
        return block

    def stop(self):
        if self._thread is None: return
        self._stop.set()
        # cancel_async can race the native thread entering read_async. Repeat
        # cancellation until it retires; never close beneath a callback.
        for _ in range(100):
            self._lib.rtlsdr_cancel_async(self._device)
            self._thread.join(.05)
            if not self._thread.is_alive(): break
        else: raise RuntimeError('RTL-SDR stream did not stop')
        self._thread = None; self._callback = None

    def close(self):
        if not self._device.value: return
        self.stop()
        _check(self._lib.rtlsdr_close(self._device), 'Close receiver')
        self._device = C.c_void_p()

    @contextmanager
    def capture(self):
        self.start()
        try: yield
        finally: self.stop()
