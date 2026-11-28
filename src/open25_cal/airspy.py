"""Receive-only libairspy binding (Airspy One/R2/Mini, not Airspy HF+).

ABI: https://github.com/airspy/airspyone_host/blob/master/libairspy/src/airspy.h
The device's tuner, sample rate and receive gain are set; its reference clock and
firmware are never written. Stop the stream before tuning to another reference.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as C
import math
import queue
import re
from typing import Iterator

import numpy as np


class AirspyError(RuntimeError):
    """A device, transport or sample-integrity operation failed."""


class _Transfer(C.Structure):
    _fields_ = [
        ("device", C.c_void_p), ("ctx", C.c_void_p), ("samples", C.c_void_p),
        ("sample_count", C.c_int), ("dropped_samples", C.c_uint64),
        ("sample_type", C.c_int),
    ]


# airspy.h uses __cdecl on Windows, including for this callback.
_Callback = C.CFUNCTYPE(C.c_int, C.POINTER(_Transfer))
_QUEUE_BLOCKS = 16


def _load(library: str | None):
    from .native import load
    lib = load("airspy.dll", library)
    signatures = {
        "airspy_list_devices": [C.POINTER(C.c_uint64), C.c_int],
        "airspy_open_sn": [C.POINTER(C.c_void_p), C.c_uint64],
        "airspy_close": [C.c_void_p],
        "airspy_get_samplerates": [C.c_void_p, C.POINTER(C.c_uint32), C.c_uint32],
        "airspy_set_samplerate": [C.c_void_p, C.c_uint32],
        "airspy_set_sample_type": [C.c_void_p, C.c_int],
        "airspy_set_linearity_gain": [C.c_void_p, C.c_uint8],
        "airspy_set_freq": [C.c_void_p, C.c_uint32],
        "airspy_start_rx": [C.c_void_p, _Callback, C.c_void_p],
        "airspy_stop_rx": [C.c_void_p],
        "airspy_is_streaming": [C.c_void_p],
    }
    try:
        for name, arguments in signatures.items():
            function = getattr(lib, name)
            function.argtypes, function.restype = arguments, C.c_int
    except AttributeError as error:
        raise AirspyError("The selected library does not provide the libairspy One API") from error
    return lib


def _check(result: int, operation: str) -> None:
    if result != 0:
        raise AirspyError(f"{operation} failed (libairspy status {result})")


def _sample_rates(lib, device):
    count=C.c_uint32()
    _check(lib.airspy_get_samplerates(device,C.byref(count),0),'Querying sample-rate count')
    if not 0<count.value<=1024:
        raise AirspyError('libairspy returned an invalid sample-rate count')
    rates=(C.c_uint32*count.value)()
    _check(lib.airspy_get_samplerates(device,rates,count.value),'Querying sample rates')
    supported=sorted({int(rate) for rate in rates if rate>0})
    if not supported:raise AirspyError('The receiver returned no usable sample rates')
    return supported


def sample_rates(serial: str, library: str | None = None) -> list[int]:
    """Query this exact receiver, then close it without configuring or streaming."""
    receiver=Airspy(serial,library=library)
    receiver._lib=_load(library)
    try:
        _check(receiver._lib.airspy_open_sn(C.byref(receiver._device),int(receiver.serial,16)),
               'Opening exact Airspy serial')
        if not receiver._device.value:raise AirspyError('libairspy returned an empty device handle')
        rates=_sample_rates(receiver._lib,receiver._device)
    except BaseException:
        receiver._close_on_error()
        raise
    receiver.close()
    return rates


def devices(library: str | None = None) -> list[str]:
    """List exact 64-bit serial numbers, without opening an arbitrary receiver."""
    lib = _load(library)
    count = lib.airspy_list_devices(None, 0)
    if count < 0:
        raise AirspyError(f"Listing Airspy devices failed (libairspy status {count})")
    if count == 0:
        return []
    serials = (C.c_uint64 * count)()
    found = lib.airspy_list_devices(serials, count)
    if found < 0:
        raise AirspyError(f"Listing Airspy devices failed (libairspy status {found})")
    return [f"{serials[i]:016X}" for i in range(min(found, count))]


class Airspy:
    def __init__(self, serial: str, library: str | None = None,
                 sample_rate: int | None = None, gain: int = 14):
        if not isinstance(serial, str) or not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{1,16}", serial):
            raise ValueError("Airspy serial must contain 1–16 hexadecimal digits")
        if sample_rate is not None and (type(sample_rate) is not int or not 0 < sample_rate < 2**32):
            raise ValueError("Sample rate must be a positive integer in Hz")
        if type(gain) is not int or not 0 <= gain <= 21:
            raise ValueError("Linearity gain must be an integer from 0 to 21")
        self.serial = f"{int(serial, 16):016X}"
        self.sample_rate = sample_rate
        self._requested_rate, self._gain, self._library = sample_rate, gain, library
        self._lib = None
        self._device = C.c_void_p()
        self._started = False
        self._callback = None
        self._error: AirspyError | None = None
        self._blocks: queue.Queue = queue.Queue(maxsize=_QUEUE_BLOCKS)

    def __enter__(self) -> Airspy:
        if self._device.value:
            raise AirspyError("The receiver is already open")
        self._lib = _load(self._library)
        try:
            _check(self._lib.airspy_open_sn(C.byref(self._device), int(self.serial, 16)), "Opening exact Airspy serial")
            if not self._device.value:
                raise AirspyError("libairspy returned an empty device handle")
            supported = _sample_rates(self._lib,self._device)
            self.sample_rate = self._requested_rate or min(supported)
            if self.sample_rate not in supported:
                raise AirspyError(f"Unsupported sample rate {self.sample_rate}; available Hz: {supported}")
            _check(self._lib.airspy_set_samplerate(self._device, self.sample_rate), "Setting sample rate")
            _check(self._lib.airspy_set_sample_type(self._device, 0), "Selecting float32 IQ")
            _check(self._lib.airspy_set_linearity_gain(self._device, self._gain), "Setting receive gain")
        except BaseException:
            self._close_on_error()
            raise
        return self

    def __exit__(self, kind, error, traceback) -> None:
        if error is None:
            self.close()
        else:
            self._close_on_error()

    def _close_on_error(self) -> None:
        try:
            self.close()
        except AirspyError:
            pass  # Preserve the original operation error; close still runs.

    def _require_open(self) -> None:
        if not self._device.value:
            raise AirspyError("Open the receiver with its context manager first")

    def tune(self, center_hz: int) -> None:
        self._require_open()
        if self._started:
            raise AirspyError("Stop the stream before tuning")
        if type(center_hz) is not int or not 24_000_000 <= center_hz <= 1_750_000_000:
            raise ValueError("Airspy center frequency must be an integer from 24 MHz to 1.75 GHz")
        _check(self._lib.airspy_set_freq(self._device, center_hz), "Tuning receiver")

    def _fail(self, message: str) -> int:
        if self._error is None:
            self._error = AirspyError(message)
        try:
            self._blocks.put_nowait(None)
        except queue.Full:
            pass
        return -1

    def _receive(self, pointer) -> int:
        try:
            if self._error is not None:
                return -1
            transfer = pointer.contents
            if transfer.dropped_samples:
                return self._fail(f"Airspy dropped {transfer.dropped_samples} samples; measurement is invalid")
            if transfer.sample_type != 0 or transfer.sample_count <= 0 or not transfer.samples:
                return self._fail("Airspy returned an invalid float32 IQ block")
            samples = C.cast(transfer.samples, C.POINTER(C.c_float))
            # libairspy owns/reuses this buffer immediately after the callback.
            block = np.ctypeslib.as_array(samples, shape=(2 * transfer.sample_count,)).view(np.complex64).copy()
            self._blocks.put_nowait(block)
            return 0
        except queue.Full:
            return self._fail("Airspy sample queue overflow; measurement is invalid")
        except Exception as error:
            return self._fail(f"Airspy callback failed: {error}")

    def start(self) -> None:
        self._require_open()
        if self._started:
            raise AirspyError("The receive stream is already started")
        self._blocks = queue.Queue(maxsize=_QUEUE_BLOCKS)
        self._error = None
        self._callback = _Callback(self._receive)
        # A failing start may have already created native threads: stop and close.
        self._started = True
        try:
            _check(self._lib.airspy_start_rx(self._device, self._callback, None), "Starting receive stream")
            if self._error is not None:
                raise self._error
        except BaseException:
            self._close_on_error()
            raise

    def read(self, timeout: float = 3.0) -> np.ndarray:
        self._require_open()
        if not self._started:
            raise AirspyError("Start the receive stream before reading")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Read timeout must be positive and finite")
        if self._error is not None:
            raise self._error
        try:
            block = self._blocks.get(timeout=timeout)
        except queue.Empty:
            if self._error is not None:
                raise self._error
            streaming = self._lib.airspy_is_streaming(self._device)
            if streaming != 1:
                raise AirspyError(f"Airspy receive stream stopped (libairspy status {streaming})")
            raise AirspyError(f"No Airspy samples arrived within {timeout:g} seconds") from None
        if self._error is not None:
            raise self._error
        return block

    def stop(self) -> None:
        if self._started:
            result = self._lib.airspy_stop_rx(self._device)
            self._started = False
            _check(result, "Stopping receive stream")
            self._callback = None  # Native callbacks have finished after stop.

    def close(self) -> None:
        if not self._device.value:
            return
        try:
            self.stop()
        finally:
            try:
                _check(self._lib.airspy_close(self._device), "Closing receiver")
            finally:
                self._device = C.c_void_p()
                self._callback = None
                self._started = False

    @contextmanager
    def capture(self) -> Iterator[Iterator[np.ndarray]]:
        self.start()
        def blocks():
            while True:
                yield self.read()
        try:
            yield blocks()
        finally:
            self.stop()
