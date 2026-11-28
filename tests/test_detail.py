import pytest
from open25_cal.detail import Detail, Control, average, statistics


def test_drift_statistics_use_sample_times_and_preserve_missing_latest():
    points=[(0,10),(1,12),(4,18),(5,None)]
    stats=statistics(points,9)
    assert stats['drift_per_minute']==pytest.approx(120)
    assert stats['peak_to_peak']==8 and stats['change']==9
    assert stats['last'] is None and stats['count']==3
    assert statistics([(0,None)]) is None


def test_display_average_does_not_bridge_gaps_or_change_raw_readings():
    raw=[(0,10),(.1,20),(.2,None),(.3,30),(.9,50)]
    assert average(raw)==[(0,10),(.1,15),(.2,None),(.3,30),(.9,50)]
    assert raw[1][1]==20


def test_detail_is_bounded_keeps_baseline_and_snapshots_are_independent():
    d=Detail();key=('transmitters',433100000)
    d.begin(433200000,2500000,[key],'Correction held')
    for i in range(10000):d.add(key,i/10,float(i))
    generation,meta,keys,points,baseline=d.snapshot(key)
    assert generation==1 and len(points)==9000 and baseline==0
    meta['active']=False;keys.clear()
    assert d.snapshot(key)[1]['active']
    d.update(active=False)
    assert not d.snapshot()[1]['active']
    d.begin(433200000,2500000,[key],'Live references')
    assert d.snapshot(key)[0]==2 and not d.snapshot(key)[3]
    with pytest.raises(ValueError):d.add(key,1,float('nan'))


def test_hold_request_is_ephemeral_and_release_clears_it():
    c=Control();assert c.get()==(False,None)
    c.request(433100000);assert c.get()==(True,433100000)
    c.release();assert not c.get()[0]
    c.request(433100000);old_revision=c.state()[2]
    c.release();c.request(433200000)
    c.finish(old_revision)
    assert c.get()==(True,433200000)
