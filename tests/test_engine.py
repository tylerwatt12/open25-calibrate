from contextlib import contextmanager
import copy
import threading
import numpy as np
import pytest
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

def run_fake(monkeypatch, seconds=110, fail=False, history=None,
             reference_mhz=None, carrier_mhz=None, missing=None, corrections=None):
    import open25_cal.dsp as dsp
    now=[0.0];stop=threading.Event();reports=[];count=[0];centers=[]
    monkeypatch.setattr(engine.time,'monotonic',lambda:now[0])
    c=Config(references=[Target.from_entry(f) for f in (reference_mhz or ['771.83125','852.4'])],
             carriers=[Target.from_entry(f) for f in (carrier_mhz or ['433.45'])])
    frequencies=[t.hz for t in c.references+c.carriers]
    def estimate(*args):
        if fail:raise RuntimeError('Receiver unplugged')
        count[0]+=1
        nominal=min(frequencies,key=lambda f:abs(f-(centers[-1]+args[2])))
        if nominal==missing:raise ValueError('No P25 sync')
        residual=nominal/scale((corrections or {}).get(nominal,.05))-(centers[-1]+args[2])
        return Estimate(residual,2,30,{'sync_bits':48 if count[0]%2 else 96,'sync_bit_errors':1})
    monkeypatch.setattr(dsp,'estimate',estimate)
    class ClockDevice(Device):
        def tune(self,hz):super().tune(hz);centers.append(hz)
        def read(self):
            now[0]+=.5
            if now[0]>=seconds:stop.set()
            return super().read()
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


def test_chart_records_corrected_hz_at_capture_for_both_groups(monkeypatch):
    from open25_cal.history import History
    h=History();h.origin=0
    reports,_=run_fake(monkeypatch,history=h)
    _,series=h.snapshot()
    captures={}
    for report in reports:
        for group in ('references','transmitters'):
            for row in report[group]:
                if row.get('accepted'):
                    captures.setdefault((group,row['known_hz'],row['elapsed_seconds']),row['error_hz'])
    for (group,hz),points in series.items():
        for stamp,value in points:
            if value is not None:
                assert value==pytest.approx(captures[group,hz,stamp],abs=1e-6)
    # Initial captures retain their old correction even after the SDR settles.
    # These Hz values would be tiny fractions if accidentally recorded in PPM.
    assert series['references',771831250][0][1]<-30
    assert series['transmitters',433450000][0][1]<-20
    assert any(abs(value)<1e-5 for _,value in series['references',771831250] if value is not None)
    assert any(abs(value)<1e-5 for _,value in series['transmitters',433450000] if value is not None)


def test_unclassified_reference_is_checking_not_an_outlier():
    from open25_cal.view import cells
    row={'known_hz':771831250,'accepted':True}
    assert cells(row,True,0,False)[4]=='◷'


@pytest.mark.parametrize('rate',[225001,2400000,2500000,10000000])
@pytest.mark.parametrize('ppm',[-12,0,12])
def test_capture_groups_cover_every_signal_with_tuner_and_channel_margin(rate,ppm):
    targets=[Target.from_entry(f) for f in ('1750','771.8','24','772.75','773.05',
                                           '773.8','851','854.5','433.1','433.8','434.05')]
    groups=engine.capture_groups(targets,rate,ppm)
    assert sorted(t.hz for group in groups for t in group)==sorted(t.hz for t in targets)
    for group in groups:
        center=engine.capture_center(group,rate,ppm)
        assert isinstance(center,int) and 24000000<=center<=1750000000
        offsets=[abs(t.hz/scale(ppm)-center) for t in group]
        assert max(offsets)<.4*rate
        assert max(offsets)+11000<rate/2
    # At the wider rates, nearby signals share a capture without absorbing
    # distant signals into the same group.
    if rate>=2400000:assert any(len(group)>1 for group in groups)


def test_capture_groups_keep_nearby_subsets_when_the_whole_list_does_not_fit():
    targets=[Target.from_entry(f) for f in ('855','433.46','852.4','433.45')]
    groups=engine.capture_groups(targets,2400000,0)
    assert [[t.hz for t in group] for group in groups]==[[433450000,433460000],[852400000],[855000000]]
    # The safe-width boundary stays outside a group, including under a changed correction.
    targets=[Target.from_entry(f) for f in ('433','434.44')]
    assert len(engine.capture_groups(targets,2400000,0))==2
    assert len(engine.capture_groups(targets,2400000,10))==1
    assert len(engine.capture_groups(targets,2400000,-10))==2


def test_grouped_references_share_iq_and_fail_independently_without_extra_sweep_votes(monkeypatch):
    from open25_cal.history import History
    observations=[];measure=engine.measurement
    def observe(iq,rate,center,target,ppm,**kwargs):
        observations.append((engine.time.monotonic(),id(iq),target.hz,kwargs.get('reference',False)))
        return measure(iq,rate,center,target,ppm,**kwargs)
    monkeypatch.setattr(engine,'measurement',observe)
    h=History();h.origin=0
    reports,_=run_fake(monkeypatch,history=h,reference_mhz=['771.8','771.8125','852.4'],
                       missing=771812500)
    first=[o for o in observations if o[3]][:3]
    assert first[0][:2]==first[1][:2] and first[0][0]!=first[2][0]
    assert any(r['listening']=='References' and r['sampling_frequency_hz']==[771800000,771812500] for r in reports)
    initial=next(r for r in reports if r['correction'])
    assert initial['references'][2].get('elapsed_seconds') is not None
    assert initial['correction']['used_reference_count']==2
    assert not initial['references'][1]['accepted']
    assert any(r['stability']['ready'] for r in reports)
    _,series=h.snapshot()
    assert all(value is None for _,value in series['references',771812500])
    assert any(value is not None for _,value in series['references',771800000])
    assert any(value is not None for _,value in series['transmitters',433450000])


def test_reference_correction_gives_each_frequency_one_vote_across_unequal_groups(monkeypatch):
    reports,_=run_fake(monkeypatch,reference_mhz=['771.8','771.8125','852.4'],
                       corrections={771800000:.04,771812500:.06,852400000:.08})
    correction=next(r['correction'] for r in reports if r['correction'])
    assert correction['used_reference_count']==3
    assert correction['ppm']==pytest.approx(.06,abs=1e-8)


@pytest.mark.parametrize('in_band_references',[False,True])
@pytest.mark.parametrize('request_phase',['TX','References'])
def test_hold_tunes_once_shares_continuous_windows_and_excludes_stale_references(monkeypatch,in_band_references,request_phase):
    from open25_cal.detail import Control, Detail
    from open25_cal import stream
    now=[0.];stop=threading.Event();control=Control();detail=Detail();reports=[];tunes=[];frames=[];latched=[]
    monkeypatch.setattr(engine.time,'monotonic',lambda:now[0])
    refs=['433.105','433.11'] if in_band_references else ['771.8','772']
    c=Config(references=[Target.from_entry(f) for f in refs],carriers=[Target.from_entry('433.1')])
    class D(Device):
        sample_rate=480000
        def tune(self,hz):super().tune(hz);tunes.append(hz)
        def read(self):now[0]+=.5;return np.ones(240000,np.complex64)
    class B:
        def __init__(self,dev,offsets):
            assert len(tunes)==latched[0][1],'Hold performed an extra retune'
            self.offsets=offsets;self.frame=0;self.tunes=len(tunes)
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def latest(self,previous,stop):
            self.frame+=1;now[0]+=.11
            assert len(tunes)==self.tunes,'The held receiver retuned'
            if self.frame==25:control.release()
            return self.frame,now[0],{key:np.ones(48000,np.complex64) for key in self.offsets},self.frame*5280
    monkeypatch.setattr(stream,'Bank',B)
    def measurement(iq,rate,center,target,ppm,**kwargs):
        if rate==48000 and len(iq)==48000:frames.append((now[0],target.hz))
        raw=target.hz/scale(.05)
        return {'known_hz':target.hz,'raw_hz':raw,'accepted':True,'error_hz':raw*scale(ppm)-target.hz,
                'details':{'sync_bits':48,'sync_bit_errors':1}}
    monkeypatch.setattr(engine,'measurement',measurement)
    requested=[False]
    def notify(r):
        reports.append(copy.deepcopy(r))
        if not requested[0] and r['listening']==request_phase and any(row.get('accepted') for row in r['transmitters']):
            requested[0]=True;latched.append((tunes[-1],len(tunes)));control.request()
        elif requested[0] and r['listening']=='Resuming scan':stop.set()
    engine.run(c,D(),stop,notify,control=control,detail=detail)
    held=[r for r in reports if r.get('hold')]
    assert held and frames and len({t for t,_ in frames})==25
    assert all(r['hold']['center_hz']==latched[0][0] for r in held)
    if in_band_references:
        assert any(r['hold']['correction_status']=='Live references' for r in held)
        assert all(len([hz for t,hz in frames if t==stamp])==3 for stamp in {t for t,_ in frames})
    else:
        assert all(r['hold']['correction_status']=='Correction held' for r in held)
        assert all(not r['stability']['ready'] for r in held)
        assert all(not row.get('used_for_correction') for r in held for row in r['references'])
        assert all(r['ppm']==pytest.approx(.05,abs=1e-8) for r in held)
    snapshot=detail.snapshot()
    assert not snapshot[0]['active'] and snapshot[1]['transmitters',c.carriers[0].hz][-1][1] is None
    assert not control.get()[0] and reports[-1]['listening']=='Stopped'


def test_window_choices_preserve_actual_center_and_cover_refs_and_transmitters():
    targets=[Target.from_entry(f) for f in ('771.8','772','433.1','433.2','433.2','852.4')]
    choices=engine.capture_windows(targets,2500000,.2,772100123)
    assert choices[0]==(772100123,(771800000,772000000))
    assert len(choices)==3
    assert {f for _,frequencies in choices for f in frequencies}=={t.hz for t in targets}
    for center,frequencies in choices:
        assert all(abs(f/scale(.2)-center)<1000000 for f in frequencies)


def test_window_switches_stay_held_without_intermediate_scan_retunes(monkeypatch):
    from open25_cal.detail import Control,Detail
    from open25_cal import stream
    c=Config(references=[Target.from_entry(f) for f in ('771.8','772')],
             carriers=[Target.from_entry(f) for f in ('433.1','433.2')])
    control=Control();detail=Detail();stop=threading.Event();tunes=[];held=[];now=[0.];opened=[]
    monkeypatch.setattr(engine.time,'monotonic',lambda:now[0])
    class D(Device):
        sample_rate=2500000
        def tune(self,hz):super().tune(hz);tunes.append(hz)
        def read(self):now[0]+=.5;return np.zeros(1250000,np.complex64)
    class B:
        def __init__(self,dev,offsets):self.offsets=offsets;self.frame=0;opened.append(tuple(offsets))
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def latest(self,previous,stop):
            self.frame+=1;now[0]+=.11
            if self.frame==3:
                if len(opened)==1:control.request(433300000)
                elif len(opened)==2:control.request(772100000)
                else:control.release()
            return self.frame,now[0],{key:np.ones(48000,np.complex64) for key in self.offsets},self.frame*5280
    monkeypatch.setattr(stream,'Bank',B)
    monkeypatch.setattr(engine,'measurement',lambda iq,rate,center,target,ppm,**kwargs:
        {'known_hz':target.hz,'raw_hz':target.hz,'accepted':True,'error_hz':0,'details':{}})
    def notify(r):
        if not opened and r['listening']=='References' and control.tuned_center() is not None:control.request()
        if r.get('hold'):held.append(r['hold']['center_hz'])
        if opened and r['listening']=='Resuming scan':stop.set()
    engine.run(c,D(),stop,notify,control=control,detail=detail)
    assert len(opened)==3 and all(key[0]=='transmitters' for key in opened[1])
    assert tunes==[tunes[0],433300000,772100000]
    assert set(held)==set(tunes) and not control.get()[0]
    assert not detail.snapshot()[0]['active']
