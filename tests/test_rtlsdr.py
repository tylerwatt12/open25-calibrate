import ctypes as C
import threading
from unittest.mock import patch
import numpy as np
import pytest
from open25_cal import rtlsdr

class Function:
    def __init__(self,fn):self.fn=fn
    def __call__(self,*args):return self.fn(*args)

class Library:
    def __init__(self):
        self.calls=[];self.cancel=threading.Event();self.ready=threading.Event();self.callback=None
        self.identity=(b'Generic',b'RTL2832U',b'00000001');self.rate=2400000;self.fail_open=0
        for name in ['get_device_count','get_device_usb_strings','open','close','set_sample_rate','get_sample_rate','get_freq_correction','set_freq_correction','get_tuner_gains','set_tuner_gain_mode','set_tuner_gain','set_agc_mode','set_center_freq','reset_buffer','read_async','cancel_async']:
            setattr(self,'rtlsdr_'+name,Function(lambda *a,n=name:self.call(n,a)))
    def call(self,n,a):
        self.calls.append((n,a))
        if n=='get_device_count':return 1
        if n=='get_device_usb_strings':
            for buf,value in zip(a[1:],self.identity):C.memmove(buf,value,len(value)+1)
        elif n=='open':
            if self.fail_open:return self.fail_open
            C.cast(a[0],C.POINTER(C.c_void_p))[0]=123
        elif n=='get_sample_rate':return self.rate
        elif n=='get_freq_correction':return 0
        elif n=='get_tuner_gains':
            if a[1] is not None:a[1][0]=0;a[1][1]=144;a[1][2]=280
            return 3
        elif n=='read_async':
            self.callback=a[1];self.ready.set();self.cancel.wait(3)
        elif n=='cancel_async':self.cancel.set()
        return 0

@pytest.fixture
def lib(monkeypatch):
    lib=Library();monkeypatch.setattr(rtlsdr,'load',lambda *a:lib);return lib

def receiver(lib):return rtlsdr.RTLSDR(0,tuple(v.decode() for v in lib.identity))

def test_generic_and_blog_discovery_and_gain(lib):
    for product in [b'RTL2832U',b'RTL-SDR Blog V4']:
        lib.identity=(b'RTLSDRBlog' if b'Blog' in product else b'Generic',product,b'00000001')
        assert rtlsdr.devices()[0][1][1]==product.decode()
        with receiver(lib) as d:
            assert d.gain==14.4;d.tune(433450000)
        assert not any(n in ['set_freq_correction','write_eeprom','set_xtal_freq'] for n,_ in lib.calls)

def test_callback_copy_conversion_and_shutdown(lib):
    with receiver(lib) as d:
        d.start();assert lib.ready.wait(1)
        raw=(C.c_ubyte*4)(0,255,127,128)
        lib.callback(raw,4,None)
        raw[0]=255
        x=d.read();np.testing.assert_allclose(x,[-127.5/128+127.5j/128,-.5/128+.5j/128])
        with pytest.raises(RuntimeError,match='Stop before tuning'):d.tune(433450000)
        d.stop();assert d._thread is None
    assert lib.calls[-1][0]=='close'

def test_invalid_callback_and_overflow_invalidate_capture(lib):
    with receiver(lib) as d:
        d.start();assert lib.ready.wait(1)
        raw=(C.c_ubyte*2)(127,128)
        for _ in range(33):d._receive(raw,2,None)
        with pytest.raises(RuntimeError,match='queue overflow'):d.read()

def test_identity_changes_do_not_open_wrong_device(lib):
    d=receiver(lib);lib.identity=(b'Other',b'Other',b'2')
    with pytest.raises(RuntimeError,match='Receiver changed'):d.__enter__()
    assert not any(n=='open' for n,_ in lib.calls)

def test_open_failure_and_short_block_are_errors(lib):
    lib.fail_open=-3
    with pytest.raises(RuntimeError,match='Open receiver'):receiver(lib).__enter__()
    lib.fail_open=0
    with receiver(lib) as d:
        d.start();assert lib.ready.wait(1)
        raw=(C.c_ubyte*3)(1,2,3);d._receive(raw,3,None)
        with pytest.raises(RuntimeError,match='Invalid RTL'):d.read()

def test_rtl_rate_choices_respect_driver_limits_and_preserve_valid_custom_rate():
    from open25_cal import receivers
    selected={'kind':'rtl'}
    rates=receivers.sample_rates(selected,1800000)
    assert 1800000 in rates and 2400000 in rates
    assert all(rtlsdr.supports_sample_rate(rate) for rate in rates)
    assert 10000000 not in receivers.sample_rates(selected,10000000)
