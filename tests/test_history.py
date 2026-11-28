import math
import threading
from open25_cal.history import History,line_segments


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


def test_display_bucketing_preserves_spikes():
    # All samples map to the same screen column; retain the vertical envelope.
    lines=line_segments([(0,.2),(.001,.9),(.002,-.5)],(0,0,100,100),100,-1,1)
    assert len(lines[0])==2 and {y for _,y in lines[0]}=={5,75}


def test_worker_and_gui_can_clear_and_snapshot_without_races():
    h=History(max_points=64);origin=h.origin
    def writer():
        for i in range(2000):h.add('references',852400000,origin+i,i/1000)
    worker=threading.Thread(target=writer);worker.start()
    while worker.is_alive():
        h.snapshot();h.clear()
    worker.join()
    assert all(len(points)<=64 for points in h.snapshot()[1].values())
