import pytest
from open25_cal.detail import Detail, Control, average


def test_snapshot_contains_references_and_transmitters_together():
    d=Detail();ref=('references',433100000);tx=('transmitters',433200000)
    d.begin(433300000,2500000,[ref,tx])
    d.add(ref,1,10);d.add(tx,1,20);d.add(tx,2,None)
    meta,series=d.snapshot()
    assert set(series)=={ref,tx} and series[tx][-1]==(2,None)
    series.clear();assert len(d.snapshot()[1])==2


def test_display_average_does_not_bridge_gaps_or_change_raw_readings():
    raw=[(0,10),(.1,20),(.2,None),(.3,30),(.9,50)]
    assert average(raw)==[(0,10),(.1,15),(.2,None),(.3,30),(.9,50)]
    assert raw[1][1]==20


def test_detail_is_bounded_and_snapshots_are_independent():
    d=Detail();key=('transmitters',433100000)
    d.begin(433200000,2500000,[key])
    for i in range(10000):d.add(key,i/10,float(i))
    meta,series=d.snapshot();points=series[key]
    assert len(points)==9000
    meta['active']=False;series.clear()
    assert d.snapshot()[0]['active']
    d.update(active=False)
    assert not d.snapshot()[0]['active']
    d.begin(433200000,2500000,[key])
    assert not d.snapshot()[1][key]
    with pytest.raises(ValueError):d.add(key,1,float('nan'))


def test_hold_request_is_ephemeral_and_release_clears_it():
    class Device:
        def tune(self,center):self.center=center
    device=Device();c=Control();assert not c.request()
    assert c.tune(device,433200000)
    c.request();assert c.get()==(True,433200000)
    assert not c.tune(device,772000000) and device.center==433200000
    old_revision=c.state()[2]
    c.release();assert c.tune(device,433300000)
    c.request();c.finish(old_revision)
    assert c.get()==(True,433300000)
    c.reset();assert c.tuned_center() is None and not c.request()


def test_switch_cannot_retune_after_release_or_supersede_a_newer_window():
    class Device:
        def __init__(self):self.tunes=[]
        def tune(self,center):self.tunes.append(center)
    d=Device();c=Control();c.tune(d,772000000);c.request()
    first=c.state()[2]
    assert c.tune(d,772000000,first) and d.tunes==[772000000]
    c.request(433200000);old=c.state()[2]
    c.request(852500000);latest=c.state()[2]
    assert not c.tune(d,433200000,old)
    assert c.tune(d,852500000,latest) and d.tunes==[772000000,852500000]
    c.finish(old);assert c.get()==(True,852500000)
    c.release();assert not c.tune(d,852500000,latest)
    assert c.tune(d,433200000)
