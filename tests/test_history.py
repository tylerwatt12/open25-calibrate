import math
import threading
import pytest
from open25_cal.history import History,line_segments,chart_ticks,time_ticks


def test_entire_session_span_is_retained_with_bounded_points():
    h=History(max_points=64);origin=h.origin
    for i in range(20000):h.add('references',771831250,origin+i,.2*math.sin(i/30))
    end,series=h.snapshot();points=series['references',771831250]
    assert len(points)<=64 and points[0][0]==0 and points[-1][0]==19999 and end==19999
    assert max(v for _,v in points)>.19 and min(v for _,v in points)<-.19


def test_clear_and_snapshots_do_not_change_existing_views():
    h=History();h.add('transmitters',433450000,h.origin+2,.1)
    end,old=h.snapshot();h.clear()
    assert old['transmitters',433450000]==((2,.1),)
    assert h.snapshot()==(0,{})


def test_missing_transmissions_break_lines_and_never_become_zero():
    h=History();origin=h.origin
    for i,value in enumerate([.1,.2,None,None,.3]):h.add('transmitters',433450000,origin+i,value)
    end,series=h.snapshot();points=series['transmitters',433450000]
    assert points==((0,.1),(1,.2),(2,None),(4,.3))
    segments=line_segments(points,(0,0,100,100),end,0,1)
    assert len(segments)==2 and segments[0]==[(0,90),(25,80)] and segments[1]==[(100,70)]


def test_dense_display_preserves_all_peaks():
    # All samples share one screen column; native drawing keeps every peak.
    lines=line_segments([(0,.2),(.001,.9),(.002,-.5)],(0,0,100,100),100,-1,1)
    assert len(lines[0])==3 and min(y for _,y in lines[0])==5 and max(y for _,y in lines[0])==75


def test_worker_and_gui_can_clear_and_snapshot_without_races():
    h=History(max_points=64);origin=h.origin
    def writer():
        for i in range(2000):h.add('references',852400000,origin+i,i/1000)
    worker=threading.Thread(target=writer);worker.start()
    while worker.is_alive():
        h.snapshot();h.clear()
    worker.join()
    assert all(len(points)<=64 for points in h.snapshot()[1].values())


def test_chart_axis_keeps_target_band_and_real_extremes_visible():
    for values in ([],[0,30],[-171.7,174.8],[2500,-400],[.001]):
        low,high,ticks=chart_ticks(values,200)
        assert low==-high and low<-100<0<100<high
        assert all(low<=value<=high for value in values)
        assert 0 in ticks and ticks[0]==low and ticks[-1]==high
        assert all(float(value).is_integer() for value in ticks)


def test_elapsed_time_ticks_include_session_end_without_crowding():
    assert time_ticks(0,1000)==[0]
    for end in (65,1264,1314,7200,86400):
        for width in (300,1000):
            ticks=time_ticks(end,width)
            assert ticks[0]==0 and ticks[-1]==end
            assert all(0<=at<=end for at in ticks)
            assert all((b-a)/end*width>=72 for a,b in zip(ticks,ticks[1:]))


def test_subpixel_segments_keep_fractional_geometry_peaks_and_gaps():
    points=[(.123,.21),(.124,.91),(.125,-.51),(.2,None),(.3,.15)]
    segments=line_segments(points,(0,0,100,100),100,-1,1,subpixel=True)
    assert len(segments)==2
    assert min(y for _,y in segments[0])==pytest.approx(4.5)
    assert max(y for _,y in segments[0])==pytest.approx(75.5)
    assert any(x!=round(x) for segment in segments for x,_ in segment)
