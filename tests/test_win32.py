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
    assert u.IsWindowEnabled(app.controls[9])
    app.enable(False)
    assert u.IsWindowEnabled(app.controls[22])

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
