"""Actual Windows control and save-path checks; no SDR hardware required."""
import sys
import ctypes as C
import pytest
pytestmark=pytest.mark.skipif(sys.platform!='win32',reason='Native Windows controls')

@pytest.fixture
def app(tmp_path):
    from open25_cal.win32 import App,u
    a=App(path=tmp_path/'calibration.conf',visible=False,discover=False)
    a.error=lambda e:pytest.fail(str(e))
    yield a
    u.DestroyWindow(a.hwnd)

def test_add_remove_save_and_reload_through_controls(app):
    from open25_cal.win32 import u,App
    from open25_cal.config import load
    assert not app.dirty
    app.set_text(21,'771.83125');app.command(22)
    app.set_text(31,'433.45');app.command(32)
    app.command(1002)
    assert not app.dirty
    c=load(app.path);assert len(c.references)==len(c.carriers)==1
    assert u.SendMessageW(app.controls[24],0x1004,0,0)==1
    # Select an actual native row, then use the same Remove command as the UI.
    from open25_cal.win32 import ITEM
    item=ITEM();item.state=2;item.state_mask=2
    u.SendMessageW(app.controls[24],0x102B,0,C.addressof(item))
    app.command(23);assert not app.config.references and app.dirty
    app.command(1002);assert not load(app.path).references

def test_native_list_text_and_columns(app):
    from open25_cal.win32 import u,ITEM,W
    app.set_text(21,'771.83125');app.command(22)
    item=ITEM();item.item=0;item.subitem=0;buf=C.create_unicode_buffer(128)
    item.text=C.cast(buf,W.LPWSTR);item.max_text=128
    u.SendMessageW(app.controls[24],0x1073,0,C.addressof(item))
    assert buf.value=='771.831250'
    app.layout()

def test_running_controls_fence_list_edits(app):
    from open25_cal.win32 import u,W
    u.IsWindowEnabled.argtypes=[W.HWND];u.IsWindowEnabled.restype=W.BOOL
    app.enable(True)
    assert not u.IsWindowEnabled(app.controls[22]) and not u.IsWindowEnabled(app.controls[33])
    assert not u.IsWindowEnabled(app.controls[12])
    assert u.IsWindowEnabled(app.controls[9])
    app.enable(False)
    assert u.IsWindowEnabled(app.controls[22])
    assert u.IsWindowEnabled(app.controls[12])


def test_msps_selection_save_and_reload(app):
    from open25_cal.win32 import u,App
    from open25_cal.config import load
    app.supported_rates=[2500000,10000000];app.auto_rate=2500000;app.render_rates(None)
    assert app.text(12)=='Auto (2.5)' and app.selected_rate() is None
    u.SendMessageW(app.controls[12],0x14E,2,0)
    u.SendMessageW(app.hwnd,0x111,12|(1<<16),0)
    assert app.dirty and app.read_fields().sample_rate==10000000
    app.command(1002)
    assert load(app.path).sample_rate==10000000 and not app.dirty
    other=App(path=app.path,visible=False,discover=False)
    try:
        assert other.selected_rate()==10000000 and not other.dirty
        other.supported_rates=[2500000,10000000];other.auto_rate=2500000
        other.render_rates(other.selected_rate())
        assert other.text(12)=='10'
        u.SendMessageW(other.controls[12],0x14E,0,0)
        u.SendMessageW(other.hwnd,0x111,12|(1<<16),0)
        other.command(1002);assert load(other.path).sample_rate is None
    finally:u.DestroyWindow(other.hwnd)


def test_rate_discovery_error_keeps_saved_choice_and_settings_clean(app,monkeypatch):
    from open25_cal.win32 import u,receivers
    app.config.sample_rate=10000000;app.load_fields();app.dirty=False
    app.devices=[{'kind':'airspy','serial':'1','label':'Test Airspy'}]
    label=C.create_unicode_buffer('Test Airspy')
    u.SendMessageW(app.controls[2],0x143,0,C.addressof(label));u.SendMessageW(app.controls[2],0x14E,0,0)
    def unavailable(*args):raise RuntimeError('Receiver busy')
    monkeypatch.setattr(receivers,'sample_rates',unavailable)
    app.update_rates()
    assert app.selected_rate()==10000000 and not app.dirty
    assert 'Receiver busy' in app.tip_text(app.controls[12])
    assert app.read_fields().sample_rate==10000000


def test_unsupported_saved_rate_is_preserved_and_rejected_before_start(app,monkeypatch):
    from open25_cal.win32 import u,receivers
    app.config.sample_rate=10000000
    app.config.add('references','771.8');app.config.add('carriers','433.1');app.load_fields()
    app.devices=[{'kind':'rtl','label':'Test RTL'}]
    label=C.create_unicode_buffer('Test RTL')
    u.SendMessageW(app.controls[2],0x143,0,C.addressof(label));u.SendMessageW(app.controls[2],0x14E,0,0)
    app.update_rates()
    assert app.selected_rate()==10000000
    monkeypatch.setattr(receivers,'open_receiver',lambda *a:pytest.fail('Unsupported rate opened hardware'))
    with pytest.raises(ValueError,match='does not support'):app.start()
    assert app.worker is None


def test_msps_selector_fits_top_row_at_minimum_window_width(app):
    from open25_cal.win32 import u,W
    u.MoveWindow(app.hwnd,0,0,1060,720,True);app.layout()
    u.GetWindowRect.argtypes=[W.HWND,C.POINTER(W.RECT)]
    previous=None
    for key in (1,2,11,12,3,4,5,6,7,8,9):
        rect=W.RECT();u.GetWindowRect(app.controls[key],C.byref(rect))
        if previous is not None:assert rect.left>=previous
        previous=rect.right

def test_real_dll_enumeration_without_hardware_has_no_loader_errors():
    from open25_cal import receivers
    found,errors=receivers.devices()
    assert not errors
    assert isinstance(found,list)

def test_live_report_is_rendered_in_both_real_tables(app):
    from open25_cal.win32 import u,ITEM,W
    row={'known_hz':433450000,'accepted':True,'used_for_correction':True,'current_ppm':.02,
         'average_ppm':.03,'current_offset_hz':8.7,'average_offset_hz':13.0,
         'average_sync_ber':.0125,'elapsed_seconds':100}
    app.reports.put({'references':[dict(row)],'transmitters':[dict(row)],'elapsed_seconds':100,
                     'stability':{'ready':True,'repeatability_hz':8},'correction':{'ppm':.02},'ppm':.02,'listening':'TX'})
    app.tick()
    for key in (24,34):
        item=ITEM();item.item=0;item.subitem=3;buf=C.create_unicode_buffer(128)
        item.text=C.cast(buf,W.LPWSTR);item.max_text=128
        u.SendMessageW(app.controls[key],0x1073,0,C.addressof(item))
        assert buf.value=='1.25%'
    assert app.text(17)=='✓ SDR stable'


def test_native_mockup_styling_and_compact_tables(app):
    from open25_cal.win32 import u, LISTDRAW, W
    from open25_cal.view import GREEN, ORANGE, GRAY
    assert app.icon
    app.config.add('references','771.83125');app.render_lists()
    assert 10 not in app.controls and 16 not in app.controls
    assert u.SendMessageW(app.controls[24],0x1037,0,0)&1
    draw=LISTDRAW();draw.draw.stage=0x30001;draw.draw.header.id=24;draw.draw.item=1;draw.subitem=4
    app.display_rows[24]=[{'accepted':True,'used_for_correction':True},{'accepted':True,'used_for_correction':False}]
    app.draw_table(draw)
    assert draw.background==0xF2F2F2 and draw.text_color==ORANGE
    draw.draw.item=0;app.draw_table(draw)
    assert draw.background==0xFFFFFF and draw.text_color==GREEN
    app.display_rows[24]=[{'accepted':False}];draw.subitem=1;app.draw_table(draw)
    assert draw.text_color==GRAY
    u.GetWindowRect.argtypes=[W.HWND,C.POINTER(W.RECT)]
    rect=W.RECT();u.GetWindowRect(app.controls[24],C.byref(rect))
    assert rect.bottom-rect.top<=114


def test_history_panel_clear_does_not_change_readings_or_configuration(app):
    app.history.add('references',771831250,app.history.origin+3,.1)
    before=app.config
    assert app.history.snapshot()[1]
    app.command(42)
    assert app.history.snapshot()==(0,{}) and app.config is before
    assert app.controls[40] and app.controls[41]


def test_chart_paints_real_native_window(app):
    from open25_cal.win32 import u,W
    app.config.add('references','771.83125');app.config.add('carriers','433.45')
    for i in range(20):
        app.history.add('references',771831250,app.history.origin+i,.01+i*.001)
        app.history.add('transmitters',433450000,app.history.origin+i,.02-i*.0005)
    app.layout()
    u.InvalidateRect(app.controls[41],None,False)
    u.UpdateWindow.argtypes=[W.HWND];u.UpdateWindow.restype=W.BOOL
    assert u.UpdateWindow(app.controls[41])


@pytest.fixture
def drawing_surface(app):
    from open25_cal.win32 import u,g,W
    u.GetDC.argtypes=[W.HWND];u.GetDC.restype=W.HDC
    u.ReleaseDC.argtypes=[W.HWND,W.HDC]
    dc=u.GetDC(app.hwnd);memory=g.CreateCompatibleDC(dc)
    bitmap=g.CreateCompatibleBitmap(dc,1000,300);old=g.SelectObject(memory,bitmap)
    try:yield memory
    finally:
        g.SelectObject(memory,old);g.DeleteObject(bitmap);g.DeleteDC(memory);u.ReleaseDC(app.hwnd,dc)


def test_shared_hz_chart_aligns_equal_errors_and_has_no_frequency_legend(drawing_surface,monkeypatch):
    from open25_cal import chart
    from open25_cal.model import Target
    lines=[];labels=[]
    polyline=chart.p.GdipDrawLines;draw_text=chart.u.DrawTextW
    def record_line(graphics,pen,points,count):
        lines.append([(points[i].x,points[i].y) for i in range(count)])
        return polyline(graphics,pen,points,count)
    def record_text(dc,text,*args):
        labels.append(text);return draw_text(dc,text,*args)
    monkeypatch.setattr(chart.p,'GdipDrawLines',record_line)
    monkeypatch.setattr(chart.u,'DrawTextW',record_text)
    ref=Target.from_entry('771.83125');tx=Target.from_entry('433.45')
    series={('references',ref.hz):[(0,25),(10,25)],('transmitters',tx.hz):[(0,25),(10,25)]}
    chart.draw(drawing_surface,1000,300,10,series,[ref],[tx],chart.g.GetStockObject(17))
    assert len(lines)==2 and lines[0]==lines[1]
    assert lines[0][-1][0]-lines[0][0][0]>850
    assert 'Frequency error · Hz' in labels and '0' in labels
    assert 'Target ±100 Hz' in labels and '+100' in labels and '-100' in labels
    assert not any('PPM' in label or '771.83125' in label or '433.45000' in label for label in labels)


def test_chart_target_band_and_antialiased_trace_are_rendered(drawing_surface):
    from open25_cal import chart
    from open25_cal.model import Target
    from open25_cal.view import trace_color
    from open25_cal.win32 import W
    chart.g.GetPixel.argtypes=[W.HDC,C.c_int,C.c_int];chart.g.GetPixel.restype=W.DWORD
    tx=Target.from_entry('433.1')
    chart.draw(drawing_surface,1000,300,10,{('transmitters',tx.hz):[(0,-75),(10,75)]},[],[tx],chart.g.GetStockObject(17))
    assert chart.g.GetPixel(drawing_surface,500,180)==chart.TARGET_FILL
    assert chart.g.GetPixel(drawing_surface,500,73)==chart.TARGET_COLOR
    # A diagonal must have blended edge pixels, rather than GDI stair steps.
    colors={chart.g.GetPixel(drawing_surface,305,y) for y in range(177,187)}
    assert colors-{chart.TARGET_FILL,trace_color(0)}


def test_clear_button_is_in_chart_header_and_still_clears_history(app):
    from open25_cal.win32 import u,W
    u.GetParent.argtypes=[W.HWND];u.GetParent.restype=W.HWND
    assert u.GetParent(app.controls[42])==app.controls[41]
    app.history.add('references',771800000,app.history.origin+2,12)
    u.SendMessageW(app.controls[41],0x111,42,app.controls[42])
    assert app.history.snapshot()==(0,{})


def test_reference_swatch_is_dashed_and_tx_swatch_is_solid(drawing_surface):
    from open25_cal import chart
    from open25_cal.view import trace_color
    from open25_cal.win32 import W
    rect=W.RECT(0,0,1000,300)
    chart.u.FillRect(drawing_surface,C.byref(rect),chart.g.GetStockObject(0))
    chart.swatch(drawing_surface,10,20,0,True)
    chart.swatch(drawing_surface,10,40,0,False)
    chart.g.GetPixel.argtypes=[W.HDC,C.c_int,C.c_int];chart.g.GetPixel.restype=W.DWORD
    reference=[chart.g.GetPixel(drawing_surface,x,20) for x in range(10,36)]
    tx=[chart.g.GetPixel(drawing_surface,x,40) for x in range(10,36)]
    assert trace_color(0) in reference and 0xFFFFFF in reference
    assert all(color==trace_color(0) for color in tx)


def test_table_frequency_postpaint_uses_chart_swatch_even_when_selected(app,monkeypatch):
    from open25_cal.win32 import u,ITEM,LISTDRAW
    from open25_cal import chart
    app.config.add('references','771.83125');app.config.add('carriers','433.45');app.render_lists()
    calls=[]
    monkeypatch.setattr(chart,'swatch',lambda dc,x,y,index,reference:calls.append((x,y,index,reference)))
    for key in (24,34):
        item=ITEM();item.state=2;item.state_mask=2
        u.SendMessageW(app.controls[key],0x102B,0,C.addressof(item))
        draw=LISTDRAW();draw.draw.header.hwnd=app.controls[key];draw.draw.header.id=key;draw.subitem=0
        draw.draw.stage=0x30001
        assert app.draw_table(draw)==0x10
        draw.draw.stage=0x30002;app.draw_table(draw)
    assert len(calls)==2 and calls[0][2:]==(0,True) and calls[1][2:]==(0,False)


def test_units_are_display_only_and_sampling_marker_is_native(app):
    from open25_cal.win32 import u,ITEM
    row={'known_hz':433450000,'accepted':True,'current_ppm':.02,'average_ppm':.03,
         'current_offset_hz':8.7,'average_offset_hz':13.,'average_sync_ber':None}
    app.report={'references':[],'transmitters':[row],'elapsed_seconds':20,'stability':{'ready':True},
                'sampling_frequency_hz':[433450000]}
    app.render_lists();assert app.cell_values[34][0][1]=='+8.7'
    u.SendMessageW(app.controls[35],0x14E,0,0);app.render_lists()
    assert app.cell_values[34][0][1]=='+0.0200' and not app.dirty
    item=ITEM();item.mask=2;item.item=0
    assert u.SendMessageW(app.controls[34],0x104B,0,C.addressof(item))
    assert item.image==0
    app.report['sampling_frequency_hz']=[];app.render_lists()
    assert u.SendMessageW(app.controls[34],0x104B,0,C.addressof(item)) and item.image==-2


def test_shared_reference_capture_marks_each_sampled_frequency(app):
    from open25_cal.win32 import u,ITEM
    frequencies=[771800000,772750000,854500000]
    app.report={'references':[{'known_hz':hz} for hz in frequencies],'transmitters':[],
                'elapsed_seconds':0,'stability':{'ready':False},
                'sampling_frequency_hz':frequencies[:2]}
    app.render_lists()
    for index,expected in enumerate((0,0,-2)):
        item=ITEM();item.mask=2;item.item=index
        assert u.SendMessageW(app.controls[24],0x104B,0,C.addressof(item))
        assert item.image==expected


def test_hiding_chart_retains_session_history(app):
    app.history.add('references',771831250,app.history.origin+3,.1)
    before=app.history.snapshot()
    app.command(1006);assert not app.show_history
    assert app.history.snapshot()==before
    app.command(1006);assert app.show_history and app.history.snapshot()==before


def test_hover_tool_registration_and_error_visibility(app):
    from open25_cal.win32 import u,TOOL,W
    buffer=C.create_unicode_buffer(512);tool=TOOL();tool.size=C.sizeof(tool);tool.hwnd=app.hwnd;tool.id=app.controls[14];tool.text=C.cast(buffer,W.LPWSTR)
    u.SendMessageW(app.tooltip,0x438,512,C.addressof(tool))
    assert buffer.value=="Correction applied numerically to TX readings."
    assert u.SendMessageW(app.tooltip,0x40D,0,0)>=9
    assert 'sync bits only' in app.tip_text(u.SendMessageW(app.controls[24],0x101F,0,0)).lower()
    app.reports.put({'references':[],'transmitters':[],'elapsed_seconds':0,'stability':{'ready':False,'repeatability_hz':None},
                     'correction':None,'ppm':0,'listening':'Stopped','error':'Receiver unplugged'})
    app.tick()
    assert app.text(17)=='Receiver error' and app.tip_text(app.controls[17])=='Receiver unplugged'


def test_hold_controls_keep_one_live_chart_and_close_resumes_scanning(app):
    from open25_cal.win32 import u,ITEM,W
    app.config.add('references','771.8');app.config.add('references','772')
    app.config.add('carriers','433.1');app.config.add('carriers','433.2');app.render_lists()
    item=ITEM();item.state=2;item.state_mask=2
    u.SendMessageW(app.controls[34],0x102B,0,C.addressof(item))
    class Device:
        def tune(self,center):pass
    class Worker:
        def is_alive(self):return True
    app.report={'sample_rate':2500000,'ppm':0}
    app.hold_control.tune(Device(),772100000);app.worker=Worker()
    try:
        app.command(43);window=app.detail_window
        assert app.hold_control.get()==(True,772100000)
        assert app.text(43)=='Resume scanning' and not app.dirty
        assert 44 not in app.controls and set(window.controls)=={51,52,53,56}
        assert window.windows[0][0]==772100000 and len(window.windows)==2
        ref=('references',771800000);tx=('transmitters',433100000)
        app.detail.begin(772100000,2500000,[ref,tx])
        app.detail.add(ref,1,10);app.detail.add(tx,1,40);window.update()
        app.detail.add(ref,2,12);app.detail.add(tx,2,42);window.update()
        assert window.current[1][ref][-1]==(2,12) and window.current[1][tx][-1]==(2,42)
        u.SendMessageW(window.controls[51],0x14E,1,0)
        u.SendMessageW(window.hwnd,0x111,51|(1<<16),0)
        assert app.hold_control.get()==(True,window.windows[1][0]) and not app.dirty
        window.update();assert not window.current[1], 'Previous-band data remained visible while switching'
        u.MoveWindow(window.hwnd,0,0,820,500,True);window.layout()
        u.GetWindowRect.argtypes=[W.HWND,C.POINTER(W.RECT)]
        end=0
        for key in (51,52,53):
            rect=W.RECT();u.GetWindowRect(window.controls[key],C.byref(rect))
            assert rect.left>=end;end=rect.right
        graph=W.RECT();u.GetWindowRect(window.controls[56],C.byref(graph))
        assert graph.bottom-graph.top>350
        u.SendMessageW(window.hwnd,0x10,0,0)
        app.tick()
        assert app.detail_window is None and not app.hold_control.get()[0]
        assert app.text(43)=='Hi-res hold'
        app.command(43);assert app.detail_window is not None
        app.command(43)
        assert app.detail_window is None and not app.hold_control.get()[0]
    finally:
        app.worker=None


def test_detail_renderer_draws_every_reference_and_transmitter_in_table_colors(drawing_surface,monkeypatch):
    from open25_cal import chart
    from open25_cal.model import Target
    from open25_cal.view import trace_color
    labels=[];paths=[];pens=[];draw=chart.u.DrawTextW;curves=chart.curves;pen=chart.p.GdipCreatePen1
    def text(dc,value,*args):labels.append(value);return draw(dc,value,*args)
    def trace(dc,groups,series,*args):paths.append((groups,series));return curves(dc,groups,series,*args)
    def color(argb,*args):pens.append(argb);return pen(argb,*args)
    monkeypatch.setattr(chart.u,'DrawTextW',text);monkeypatch.setattr(chart,'curves',trace)
    monkeypatch.setattr(chart.p,'GdipCreatePen1',color)
    refs=[Target.from_entry('433.1'),Target.from_entry('433.2')]
    txs=[Target.from_entry('433.3'),Target.from_entry('433.4')]
    points=[(0,40),(.1,42),(.2,None),(.3,43),(.9,41)]
    series={('references',refs[1].hz):points,('transmitters',txs[0].hz):points}
    chart.draw_detail(drawing_surface,1000,300,series,60,chart.g.GetStockObject(17),refs,txs)
    assert len(paths)==2 and paths[0][1]==series
    assert set(paths[1][1])==set(series)
    assert paths[1][1]['references',refs[1].hz][1][1]==41
    assert paths[1][1]['transmitters',txs[0].hz][2][1] is None
    assert paths[0][0]==[('references',refs),('transmitters',txs)]
    assert chart._argb(trace_color(1)) in pens and chart._argb(trace_color(0)) in pens
    assert 'Hz' in labels and not any('Green' in label or 'Frequency error' in label for label in labels)


def test_new_readings_do_not_move_controls_but_new_rows_still_resize_them(app,monkeypatch):
    from open25_cal.win32 import u
    app.config.add('references','433.1');app.config.add('carriers','433.2');app.render_lists()
    moves=[];move=u.MoveWindow
    def record(*args):moves.append(args);return move(*args)
    monkeypatch.setattr(u,'MoveWindow',record)
    for i in range(10):
        app.report={'references':[{'known_hz':433100000,'accepted':True,'current_ppm':i/1000}],
                    'transmitters':[{'known_hz':433200000,'accepted':True,'current_offset_hz':i}],
                    'elapsed_seconds':i,'stability':{'ready':False}}
        app.render_lists()
    assert not moves
    app.report=None;app.config.add('carriers','433.3');app.render_lists()
    assert moves


def test_hold_keeps_detail_cadence_without_repainting_session_overview_for_every_reading(app,monkeypatch):
    from open25_cal.win32 import u
    paints=[];invalidate=u.InvalidateRect
    def record(hwnd,*args):
        if hwnd==app.controls[41]:paints.append(hwnd)
        return invalidate(hwnd,*args)
    monkeypatch.setattr(u,'InvalidateRect',record)
    for i in range(10):
        app.reports.put({'references':[],'transmitters':[],'elapsed_seconds':i/10,
                         'stability':{'ready':False,'repeatability_hz':None},'ppm':0,
                         'correction':None,'listening':'Hi-res hold',
                         'hold':{'correction_status':'Live references'}})
        app.tick()
    assert len(paints)==2


def test_unchanged_button_text_does_not_trigger_native_redraws(app,monkeypatch):
    from open25_cal.win32 import u
    writes=[];set_text=u.SetWindowTextW
    def record(hwnd,value):writes.append((hwnd,value));return set_text(hwnd,value)
    monkeypatch.setattr(u,'SetWindowTextW',record)
    for _ in range(10):app.set_text(43,'Hi-res hold')
    assert not writes
    app.set_text(43,'Resume scanning')
    assert writes==[(app.controls[43],'Resume scanning')]
