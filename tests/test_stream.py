import threading
import time
import queue
import numpy as np
import pytest
from scipy import signal
from open25_cal.stream import Channel, Bank


@pytest.mark.parametrize('rate',[48000,96000,2400000,2500000,10000000])
def test_streaming_channel_preserves_phase_filter_state_and_sample_counts(rate):
    offset=rate*.13
    rng=np.random.default_rng(42)
    iq=(rng.normal(size=20000)+1j*rng.normal(size=20000)).astype(np.complex64)
    channel=Channel(rate,offset)
    boundaries=[0,1,37,4096,5007,8192,15000,len(iq)]
    actual=np.concatenate([channel.feed(iq[a:b]) for a,b in zip(boundaries,boundaries[1:])])
    expected=iq*np.exp(-2j*np.pi*offset*np.arange(len(iq))/rate)
    for stage in channel.stages:
        count=len(expected)//stage.down*stage.down
        expected=signal.upfirdn(stage.taps,expected[:count],stage.up,stage.down)[:count*stage.up//stage.down]
    np.testing.assert_allclose(actual,expected,atol=2e-5)
    assert abs(len(actual)-len(iq)*48000/rate)<25
    assert all(len(stage.pending)<stage.down for stage in channel.stages)


def test_channelized_cw_and_p25_keep_independent_frequency_errors():
    from test_dsp import p25_reference, RATE, TARGET
    from open25_cal.dsp import estimate
    iq=p25_reference(offset=31,duration=1.4,snr=45)
    t=np.arange(len(iq))/RATE
    iq+=.5*np.exp(2j*np.pi*(-18000-17)*t)
    results=[]
    for offset,waveform in [(TARGET,'p25'),(-18000,'cw')]:
        channel=Channel(RATE,offset)
        x=np.concatenate([channel.feed(iq[i:i+7001]) for i in range(0,len(iq),7001)])
        results.append(estimate(x[-48000:],48000,0,waveform).offset_hz)
    assert results[0]==pytest.approx(31,abs=3)
    assert results[1]==pytest.approx(-17,abs=1)


def test_bank_keeps_acquiring_and_bounds_memory_for_slow_consumer():
    class Device:
        sample_rate=48000
        def read(self):
            time.sleep(.001)
            return np.ones(4800,np.complex64)
    stop=threading.Event()
    with Bank(Device(),{'signal':0}) as bank:
        first=bank.latest(0,stop)
        assert first and len(first[2]['signal'])==48000
        time.sleep(.03)
        second=bank.latest(first[0],stop)
        assert second[0]>first[0] and len(second[2]['signal'])==48000
        stop.set();assert bank.latest(second[0],stop) is None
    assert not bank.thread.is_alive()


def test_bank_propagates_sample_loss_without_presenting_a_valid_window():
    class Device:
        sample_rate=48000
        def read(self):raise RuntimeError('Dropped samples')
    with pytest.raises(RuntimeError,match='Dropped samples'):
        with Bank(Device(),{'signal':0}) as bank:bank.latest(0,threading.Event())


@pytest.mark.parametrize('rate',[2500000,10000000])
def test_high_rate_channel_rejects_strong_aliases_without_biasing_cw(rate):
    from open25_cal.dsp import estimate
    t=np.arange(round(rate*.3))/rate
    offset=rate*.13
    iq=(np.exp(2j*np.pi*(offset+37.25)*t)+5*np.exp(2j*np.pi*(offset+rate/5-100)*t)).astype(np.complex64)
    channel=Channel(rate,offset)
    x=np.concatenate([channel.feed(iq[i:i+262144]) for i in range(0,len(iq),262144)])
    assert estimate(x[100:],48000,0,'cw').offset_hz==pytest.approx(37.25,abs=.1)


@pytest.mark.parametrize('span',[1225000,1999999.8,2000000])
def test_shared_high_rate_band_keeps_all_channels_and_rejects_folded_neighbors(span):
    from open25_cal.dsp import estimate
    class Device:sample_rate=10000000
    offsets={i:-span/2+i*span/5 for i in range(6)}
    bank=Bank(Device(),offsets)
    assert bank.processing_rate<Device.sample_rate
    if span==2000000:assert bank.processing_rate==2500000
    t=np.arange(3000000)/Device.sample_rate
    target=offsets[0]
    iq=(np.exp(2j*np.pi*(target+37.25)*t)+5*np.exp(2j*np.pi*(target+bank.processing_rate-100)*t)).astype(np.complex64)
    pieces=[]
    for i in range(0,len(iq),65536):pieces.append(bank._channelize(iq[i:i+65536])[0])
    x=np.concatenate(pieces)
    assert estimate(x[100:],48000,0,'cw').offset_hz==pytest.approx(37.25,abs=.2)


def test_small_callbacks_are_batched_without_changing_the_contiguous_signal():
    class Device:
        sample_rate=48000
        def read(self):
            time.sleep(.001)
            return np.ones(480,np.complex64)
    stop=threading.Event();bank=Bank(Device(),{'signal':0});sizes=[];channelize=bank._channelize
    def observe(block):sizes.append(len(block));return channelize(block)
    bank._channelize=observe
    with bank:
        snapshot=bank.latest(0,stop);stop.set()
    assert sizes and all(size==4800 for size in sizes)
    expected=Bank(Device(),{'signal':0})._channelize(np.ones(snapshot[0],np.complex64))['signal'][-48000:]
    np.testing.assert_allclose(snapshot[2]['signal'],expected,atol=2e-5)
