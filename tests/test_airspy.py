import ctypes as C
import unittest
from unittest.mock import patch

import numpy as np

from open25_cal import airspy


class Function:
    def __init__(self, body):
        self.body = body
        self.argtypes = self.restype = None

    def __call__(self, *arguments):
        return self.body(*arguments)


class Library:
    def __init__(self):
        self.calls = []
        self.fail = {}
        self.callback = None
        self.on_stop = self.on_close = None
        self.streaming = 1
        for name in ["list_devices", "open_sn", "close", "get_samplerates",
                     "set_samplerate", "set_sample_type", "set_linearity_gain",
                     "set_freq", "start_rx", "stop_rx", "is_streaming"]:
            setattr(self, "airspy_" + name, Function(lambda *args, name=name: self.call(name, args)))

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "list_devices":
            if args[0] is not None:
                args[0][0] = 0x26A464DC2671694F
            return self.fail.get(name, 1)
        if name == "open_sn":
            C.cast(args[0], C.POINTER(C.c_void_p))[0] = 123
        elif name == "get_samplerates":
            if args[2] == 0:
                C.cast(args[1], C.POINTER(C.c_uint32))[0] = 3
            else:
                for i, rate in enumerate([10_000_000, 2_500_000, 3_000_000]):
                    args[1][i] = rate
        elif name == "start_rx":
            self.callback = args[1]
        elif name == "stop_rx":
            if self.on_stop:
                self.on_stop()
            self.callback = None
        elif name == "close" and self.on_close:
            self.on_close()
        elif name == "is_streaming":
            return self.streaming
        return self.fail.get(name, 0)

    def emit(self, values=None, dropped=0, sample_type=0, count=None):
        values = np.asarray([1 + 2j, 3 + 4j] if values is None else values, dtype=np.complex64)
        transfer = airspy._Transfer(None, None, values.ctypes.data,
                                    len(values) if count is None else count, dropped, sample_type)
        result = self.callback(C.pointer(transfer))
        return values, result


class AirspyTests(unittest.TestCase):
    def setUp(self):
        self.library = Library()
        self.patcher = patch.object(airspy.C, "CDLL", return_value=self.library)
        self.loader = self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def receiver(self, **kwargs):
        return airspy.Airspy("26A464DC2671694F", library="test-libairspy", **kwargs)

    def names(self):
        return [name for name, _ in self.library.calls]

    def test_exact_serial_minimum_rate_and_cdecl_signatures(self):
        with self.receiver() as receiver:
            self.assertEqual(receiver.sample_rate, 2_500_000)
            receiver.tune(433_625_000)
            open_args = next(args for name, args in self.library.calls if name == "open_sn")
            self.assertEqual(open_args[1], 0x26A464DC2671694F)
            self.assertEqual(self.library.airspy_start_rx.argtypes,
                             [C.c_void_p, airspy._Callback, C.c_void_p])
            self.assertEqual(self.library.airspy_start_rx.restype, C.c_int)
            self.assertEqual(self.library.airspy_open_sn.argtypes[1], C.c_uint64)
            self.assertEqual(self.library.airspy_set_freq.argtypes[1], C.c_uint32)
            self.assertTrue(airspy._Callback._flags_ & C._FUNCFLAG_CDECL)
        self.assertEqual(self.names()[-1], "close")

    def test_rate_query_closes_exact_receiver_without_configuring_or_streaming(self):
        rates=airspy.sample_rates('26A464DC2671694F',library='test-libairspy')
        self.assertEqual(rates,[2500000,3000000,10000000])
        self.assertEqual(self.names(),['open_sn','get_samplerates','get_samplerates','close'])
        self.assertEqual(self.library.calls[0][1][1],0x26A464DC2671694F)

    def test_failed_rate_query_still_closes_receiver(self):
        self.library.fail['get_samplerates']=-1
        with self.assertRaisesRegex(airspy.AirspyError,'sample-rate count'):
            airspy.sample_rates('26A464DC2671694F',library='test-libairspy')
        self.assertEqual(self.names(),['open_sn','get_samplerates','close'])

    def test_selected_ten_msps_is_passed_to_native_receiver(self):
        with self.receiver(sample_rate=10000000) as receiver:
            self.assertEqual(receiver.sample_rate,10000000)
            rate_args=next(args for name,args in self.library.calls if name=='set_samplerate')
            self.assertEqual(rate_args[1],10000000)

    def test_transfer_abi_fields(self):
        self.assertEqual([name for name, _ in airspy._Transfer._fields_],
                         ["device", "ctx", "samples", "sample_count", "dropped_samples", "sample_type"])
        if C.sizeof(C.c_void_p) == 8:
            self.assertEqual(C.sizeof(airspy._Transfer), 48)
            self.assertEqual(airspy._Transfer.dropped_samples.offset, 32)
            self.assertEqual(airspy._Transfer.sample_type.offset, 40)

    def test_device_listing_does_not_open_an_arbitrary_device(self):
        self.assertEqual(airspy.devices("test-libairspy"), ["26A464DC2671694F"])
        self.assertEqual(self.names(), ["list_devices", "list_devices"])

    def test_explicit_library_is_used(self):
        airspy._load("explicit-airspy")
        self.loader.assert_called_once_with("explicit-airspy")

    def test_device_listing_failure_is_explicit(self):
        self.library.fail["list_devices"] = -1000
        with self.assertRaisesRegex(airspy.AirspyError, "Listing.*-1000"):
            airspy.devices("test-libairspy")

    def test_callback_copies_foreign_memory(self):
        with self.receiver() as receiver:
            receiver.start()
            foreign, result = self.library.emit()
            self.assertEqual(result, 0)
            foreign[:] = 9 + 10j
            received = receiver.read(.001)
            self.assertEqual(received.dtype, np.complex64)
            np.testing.assert_array_equal(received, [1 + 2j, 3 + 4j])
            self.assertFalse(np.shares_memory(received, foreign))

    def test_dropped_samples_invalidate_even_queued_samples(self):
        with self.receiver() as receiver:
            receiver.start()
            self.library.emit()
            _, result = self.library.emit(dropped=12)
            self.assertNotEqual(result, 0)
            with self.assertRaisesRegex(airspy.AirspyError, "dropped 12"):
                receiver.read(.001)
            with self.assertRaisesRegex(airspy.AirspyError, "dropped 12"):
                receiver.read(.001)

    def test_queue_overflow_is_explicit(self):
        with self.receiver() as receiver:
            receiver.start()
            for _ in range(airspy._QUEUE_BLOCKS):
                self.assertEqual(self.library.emit()[1], 0)
            self.assertNotEqual(self.library.emit()[1], 0)
            with self.assertRaisesRegex(airspy.AirspyError, "queue overflow"):
                receiver.read(.001)

    def test_invalid_transfer_returns_failure_without_escaping_callback(self):
        for kwargs in [{"sample_type": 1}, {"count": 0}]:
            with self.subTest(kwargs=kwargs), self.receiver() as receiver:
                receiver.start()
                self.assertNotEqual(self.library.emit(**kwargs)[1], 0)
                with self.assertRaisesRegex(airspy.AirspyError, "invalid float32 IQ"):
                    receiver.read(.001)

    def test_read_timeout_and_stream_error(self):
        with self.receiver() as receiver:
            receiver.start()
            with self.assertRaisesRegex(airspy.AirspyError, "No Airspy samples"):
                receiver.read(.001)
            self.library.streaming = -1002
            with self.assertRaisesRegex(airspy.AirspyError, "stream stopped.*-1002"):
                receiver.read(.001)

    def test_tune_requires_stop_and_restarts_discard_old_samples(self):
        with self.receiver() as receiver:
            receiver.start()
            self.library.emit()
            with self.assertRaisesRegex(airspy.AirspyError, "Stop the stream"):
                receiver.tune(433_450_000)
            receiver.stop()
            receiver.tune(433_450_000)
            receiver.start()
            with self.assertRaisesRegex(airspy.AirspyError, "No Airspy samples"):
                receiver.read(.001)

    def test_callback_kept_alive_until_native_stop_completes(self):
        with self.receiver() as receiver:
            receiver.start()
            self.library.on_stop = lambda: self.assertIsNotNone(receiver._callback)
            receiver.stop()
            self.assertIsNone(receiver._callback)

    def test_start_failure_stops_then_closes_partial_stream(self):
        self.library.fail["start_rx"] = -6
        with self.receiver() as receiver:
            with self.assertRaisesRegex(airspy.AirspyError, "Starting.*-6"):
                receiver.start()
            self.assertEqual(self.names()[-2:], ["stop_rx", "close"])
            self.assertIsNone(receiver._device.value)
            self.assertIsNone(receiver._callback)

    def test_configuration_failure_closes_open_device(self):
        self.library.fail["set_linearity_gain"] = -1000
        with self.assertRaisesRegex(airspy.AirspyError, "gain.*-1000"):
            with self.receiver():
                self.fail("must not enter after configuration failure")
        self.assertEqual(self.names()[-1], "close")

    def test_stop_failure_still_closes_with_callback_alive(self):
        receiver = self.receiver().__enter__()
        receiver.start()
        self.library.fail["stop_rx"] = -1000
        self.library.on_close = lambda: self.assertIsNotNone(receiver._callback)
        with self.assertRaisesRegex(airspy.AirspyError, "Stopping.*-1000"):
            receiver.close()
        self.assertEqual(self.names()[-1], "close")
        self.assertIsNone(receiver._device.value)

    def test_capture_stops_when_consumer_raises(self):
        with self.receiver() as receiver:
            with self.assertRaisesRegex(ValueError, "consumer"):
                with receiver.capture() as samples:
                    self.library.emit()
                    self.assertEqual(len(next(samples)), 2)
                    raise ValueError("consumer")
            self.assertFalse(receiver._started)

    def test_explicit_unsupported_rate_fails_before_capture(self):
        with self.assertRaisesRegex(airspy.AirspyError, "Unsupported sample rate"):
            with self.receiver(sample_rate=123):
                self.fail("unsupported rate")
        self.assertEqual(self.names()[-1], "close")

    def test_invalid_input_does_not_open_hardware(self):
        for kwargs in [{"serial": "not-hex"}, {"serial": "1" * 17}, {"serial": "1", "gain": 22},
                       {"serial": "1", "sample_rate": 0}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                airspy.Airspy(**kwargs)
        self.assertFalse(self.loader.called)


if __name__ == "__main__":
    unittest.main()
