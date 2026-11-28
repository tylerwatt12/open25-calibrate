"""Owned native drift-detail window; freezing the view never stops acquisition."""
import ctypes as C
import uuid
from .detail import statistics


class DetailWindow:
    def __init__(self, app):
        from . import win32 as n
        self.n, self.app = n, app
        self.controls = {}
        self.keys = []
        self.generation = -1
        self.frozen = None
        self.current = None
        self.proc_ref = n.WNDPROC(self.proc)
        self.canvas_proc_ref = n.WNDPROC(self.canvas_proc)
        name = 'Open25Detail' + uuid.uuid4().hex
        for cls, proc in ((name, self.proc_ref), (name+'Canvas', self.canvas_proc_ref)):
            wc = n.WNDCLASS(3, proc, 0, 0, app.instance, app.icon,
                           n.u.LoadCursorW(None, C.c_void_p(32512)), C.c_void_p(16), None, cls)
            if not n.u.RegisterClassW(C.byref(wc)): raise C.WinError(C.get_last_error())
        self.hwnd = n.u.CreateWindowExW(0, name, 'Hi-res drift detail — Open25 Calibrate',
                                      0x00CF0000, 140, 100, 1000, 650, app.hwnd, None, app.instance, None)
        def control(key, cls, text='', style=0):
            h=n.u.CreateWindowExW(0,cls,text,0x50000000|style,0,0,1,1,self.hwnd,C.c_void_p(key),app.instance,None)
            if not h: raise C.WinError(C.get_last_error())
            self.controls[key]=h;n.u.SendMessageW(h,0x30,app.font,1)
        control(51,'COMBOBOX','',0x00210003)
        control(52,'COMBOBOX','',0x00210003)
        control(53,'COMBOBOX','',0x00210003)
        for key, labels, selected in [(52,['Last 10 seconds','Last 60 seconds','Last 5 minutes'],1),
                                      (53,['Fine Hz scale','Include ±100 Hz'],0)]:
            for label in labels:
                buffer=C.create_unicode_buffer(label);n.u.SendMessageW(self.controls[key],0x143,0,C.addressof(buffer))
            n.u.SendMessageW(self.controls[key],0x14E,selected,0)
        control(54,'BUTTON','Freeze chart',0x10000)
        control(55,'BUTTON','Hi-res hold',0x10000)
        control(56,name+'Canvas')
        control(57,'STATIC','Select a row in the main window, then click Hi-res hold.')
        control(58,'STATIC','Waiting for readings')
        control(59,'STATIC','Readings: thin blue · 0.5 s average: bold blue')
        control(60,'STATIC','Move over the chart to inspect a reading.')
        self.layout();self.update()
        n.u.ShowWindow(self.hwnd,5)

    def text(self,key,value):
        self.n.u.SetWindowTextW(self.controls[key],str(value))

    def selected(self,key):
        return self.n.u.SendMessageW(self.controls[key],0x147,0,0)

    def layout(self):
        if not self.controls:return
        n=self.n;rect=n.W.RECT();n.u.GetClientRect(self.hwnd,C.byref(rect));w,h=rect.right,rect.bottom
        positions={51:(16,16,230,240),52:(258,16,170,180),53:(440,16,170,180),
                   55:(w-166,16,150,30),57:(16,58,w-32,48),58:(16,110,w-32,54),
                   56:(16,174,w-32,max(100,h-270)),59:(16,h-86,w-200,26),
                   54:(w-166,h-86,150,30),60:(16,h-46,w-32,28)}
        for key,box in positions.items():n.u.MoveWindow(self.controls[key],*box,True)

    def update(self):
        n=self.n
        latest=self.app.detail.snapshot()
        new_hold=latest[0]!=self.generation
        if new_hold:
            self.generation=latest[0];self.frozen=None
        keys=latest[2]
        if keys!=self.keys:
            previous=self.keys[self.selected(51)] if 0<=self.selected(51)<len(self.keys) else None
            self.keys=keys;n.u.SendMessageW(self.controls[51],0x14B,0,0)
            for group,hz in keys:
                label=C.create_unicode_buffer(f'{hz/1e6:.6f} MHz · '+('Reference' if group=='references' else 'TX'))
                n.u.SendMessageW(self.controls[51],0x143,0,C.addressof(label))
            n.u.SendMessageW(self.controls[51],0x14E,keys.index(previous) if previous in keys else 0,0)
        if new_hold:
            anchor=self.app.hold_control.get()[1]
            selected=next((i for i,key in enumerate(keys) if key[1]==anchor),None)
            if selected is not None:n.u.SendMessageW(self.controls[51],0x14E,selected,0)
        index=self.selected(51);key=keys[index] if 0<=index<len(keys) else None
        self.current=self.frozen if self.frozen is not None else self.app.detail.snapshot(key)
        _,meta,_,points,baseline=self.current
        self.text(54,'Live view' if self.frozen is not None else 'Freeze chart')
        requested=self.app.hold_control.get()[0]
        self.text(55,'Resume scanning' if requested else 'Hi-res hold')
        if meta.get('center_hz'):
            center=meta['center_hz'];rate=meta['sample_rate']
            state='Hi-res hold' if meta.get('active') else 'Hold ended'
            if self.frozen is not None:state='Chart frozen · acquisition continues' if latest[1].get('active') else 'Chart frozen · hold ended'
            self.text(57,f'{state} · {(center-.4*rate)/1e6:.6f}–{(center+.4*rate)/1e6:.6f} MHz\n'
                         f'{meta["correction_status"]} · {meta.get("updates_per_second",0):.1f} updates/s · 1 s overlapping measurement windows')
        span=(10,60,300)[max(0,self.selected(52))]
        visible=[p for p in points if p[0]>=points[-1][0]-span] if points else []
        stats=statistics(visible,baseline)
        def value(v):return '—' if v is None else f'{v:+.2f}'
        if stats:
            self.text(58,f'Now {value(stats["last"])} Hz    Min {value(stats["minimum"])}    Max {value(stats["maximum"])}    Peak-to-peak {stats["peak_to_peak"]:.2f} Hz\n'
                         f'Change since hold {value(stats["change"])} Hz    Drift {value(stats["drift_per_minute"])} Hz/min    {stats["count"]} valid windows in view')
        else:self.text(58,'Waiting for a valid signal in this band')
        n.u.InvalidateRect(self.controls[56],None,False)

    def canvas_proc(self,hwnd,message,wparam,lparam):
        n=self.n
        if message in (0xF,0x318):
            rect=n.W.RECT();n.u.GetClientRect(hwnd,C.byref(rect));w,h=rect.right,rect.bottom
            if w<=0 or h<=0:return 0
            points=self.current[3] if self.current else ()
            span=(10,60,300)[max(0,self.selected(52))]
            def draw(dc):n.chart.draw_detail(dc,w,h,points,span,self.app.chart_font,self.selected(53)==1)
            if message==0x318:draw(wparam)
            else:
                paint=n.PAINT();dc=n.u.BeginPaint(hwnd,C.byref(paint));memory=n.g.CreateCompatibleDC(dc)
                bitmap=n.g.CreateCompatibleBitmap(dc,w,h);old=n.g.SelectObject(memory,bitmap)
                try:draw(memory);n.g.BitBlt(dc,0,0,w,h,memory,0,0,0xCC0020)
                finally:n.g.SelectObject(memory,old);n.g.DeleteObject(bitmap);n.g.DeleteDC(memory);n.u.EndPaint(hwnd,C.byref(paint))
            return 0
        if message==0x200 and self.current and self.current[3]:
            points=self.current[3];rect=n.W.RECT();n.u.GetClientRect(hwnd,C.byref(rect))
            span=(10,60,300)[max(0,self.selected(52))];end=points[-1][0];start=max(points[0][0],end-span)
            at=start+max(0,min(1,((lparam&0xffff)-86)/max(1,rect.right-106)))*max(1,end-start)
            t,v=min(points,key=lambda p:abs(p[0]-at))
            self.text(60,f'{t-end:+.2f} s from latest · '+('Signal unavailable' if v is None else f'{v:+.3f} Hz · individual measurement'))
            return 0
        if message==0x14:return 1
        return n.u.DefWindowProcW(hwnd,message,wparam,lparam)

    def proc(self,hwnd,message,wparam,lparam):
        n=self.n
        try:
            if message==5:self.layout();return 0
            if message==0x24:
                a=C.cast(lparam,C.POINTER(C.c_long));a[6]=820;a[7]=500;return 0
            if message==0x111:
                key=wparam&0xffff;notification=wparam>>16
                if key==54:
                    self.frozen=None if self.frozen is not None else self.current
                elif key==55:self.app.toggle_hold()
                elif key==51 and notification==1:self.frozen=None
                self.update();return 0
            if message==0x10:n.u.DestroyWindow(hwnd);return 0
            if message==2:self.app.detail_window=None;return 0
        except Exception as error:self.app.error(error);return 0
        return n.u.DefWindowProcW(hwnd,message,wparam,lparam)
