from contextlib import contextmanager
import copy
import threading
import numpy as np
from open25_cal import engine
from open25_cal.config import Config
from open25_cal.model import Target, scale
from open25_cal.dsp import Estimate

class Device:
    sample_rate=48000;serial='test';closed=False;streaming=False
    def __enter__(self):return self
    def __exit__(self,*args):self.closed=True
    def tune(self,hz):assert not self.streaming
    def read(self):return np.ones(24000,dtype=np.complex64)
    @contextmanager
    def capture(self):
        self.streaming=True
        try:yield
        finally:self.streaming=False

def run_fake(monkeypatch, seconds=110, fail=False, history=None):
    import open25_cal.dsp as dsp
    now=[0.0];stop=threading.Event();reports=[];count=[0];centers=[]
    monkeypatch.setattr(engine.time,'monotonic',lambda:now[0])
    def estimate(*args):
        if fail:raise RuntimeError('Receiver unplugged')
        count[0]+=1
        nominal=min([771831250,852400000,433450000],key=lambda f:abs(f-(centers[-1]+args[2])))
        residual=nominal/scale(.05)-(centers[-1]+args[2])
        return Estimate(residual,2,30,{'sync_bits':48 if count[0]%2 else 96,'sync_bit_errors':1})
    monkeypatch.setattr(dsp,'estimate',estimate)
    class ClockDevice(Device):
        def tune(self,hz):super().tune(hz);centers.append(hz)
        def read(self):
            now[0]+=.5
            if now[0]>=seconds:stop.set()
            return super().read()
    c=Config(references=[Target.from_entry('771.83125'),Target.from_entry('852.4')],carriers=[Target.from_entry('433.45')])
    d=ClockDevice()
    engine.run(c,d,stop,lambda r:reports.append(copy.deepcopy(r)),history)
    return reports,d

def test_continuous_loop_uses_correction_bounded_averages_and_releases(monkeypatch):
    reports,d=run_fake(monkeypatch)
    assert d.closed and not d.streaming
    valid=[r for r in reports if any(t.get('accepted') for t in r['transmitters'])]
    assert valid and any(r['correction'] for r in valid)
    assert any(r['stability']['ready'] for r in valid)
    last=reports[-1]
    assert last['listening']=='Stopped' and not any(t['accepted'] for t in last['transmitters'])
    assert 'estimates' not in last and 'history' not in last
    bers=[t['average_sync_ber'] for t in last['transmitters']]
    assert all(1/96 <= value <= 1/48 for value in bers)
    observations={t['elapsed_seconds']:t for r in valid for t in r['transmitters'] if t.get('accepted')}
    recent=[t for at,t in observations.items() if at>=last['elapsed_seconds']-90]
    expected=sum(t['details']['sync_bit_errors'] for t in recent)/sum(t['details']['sync_bits'] for t in recent)
    assert abs(bers[0]-expected)<1e-12

def test_device_failure_invalidates_quality_and_releases(monkeypatch):
    reports,d=run_fake(monkeypatch,fail=True)
    assert d.closed and reports[-1]['error']=='Receiver unplugged'
    assert not reports[-1]['stability']['ready']


def test_view_does_not_present_carrier_as_zero_ber():
    from open25_cal.view import cells
    row={'known_hz':433450000,'accepted':False,'elapsed_seconds':5,'current_offset_hz':10,'average_sync_ber':None}
    values=cells(row,False,17,False)
    assert values[3]=='—' and values[4]=='—'


def test_reference_scans_do_not_clear_latest_transmitter_result(monkeypatch):
    reports,_=run_fake(monkeypatch)
    found=False
    for r in reports:
        row=r['transmitters'][0]
        if r['listening'].startswith('References') and 'raw_hz' in row:
            found=True
            assert row['accepted']
            from open25_cal.view import cells
            assert cells(row,False,r['elapsed_seconds'],r['stability']['ready'])[4] in ('✓','○')
    assert found


def test_history_gets_every_valid_capture_and_stop_gap(monkeypatch):
    from open25_cal.history import History
    h=History();h.origin=0
    reports,_=run_fake(monkeypatch,history=h)
    end,series=h.snapshot()
    for key in [('references',771831250),('references',852400000),('transmitters',433450000)]:
        assert any(value is not None for _,value in series[key])
        assert series[key][-1][1] is None
    assert end>=100


def test_unclassified_reference_is_checking_not_an_outlier():
    from open25_cal.view import cells
    row={'known_hz':771831250,'accepted':True}
    assert cells(row,True,0,False)[4]=='◷'
