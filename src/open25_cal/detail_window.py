"""Live held-window chart; closing it returns to scanning."""
import ctypes as C
import uuid


class DetailWindow:
    def __init__(self, app):
        from . import win32 as n
        self.n, self.app = n, app
        self.controls = {}
        self.current = None
        report=app.report or {}
        self.windows=n.engine.capture_windows(app.config.references+app.config.carriers,
            report.get('sample_rate') or app.selected_rate() or app.auto_rate,
            report.get('ppm',app.config.ppm),app.hold_control.get()[1])
        self.proc_ref = n.WNDPROC(self.proc)
        self.canvas_proc_ref = n.WNDPROC(self.canvas_proc)
        name = 'Open25Detail' + uuid.uuid4().hex
        for cls, proc in ((name, self.proc_ref), (name+'Canvas', self.canvas_proc_ref)):
            wc = n.WNDCLASS(3, proc, 0, 0, app.instance, app.icon,
                           n.u.LoadCursorW(None, C.c_void_p(32512)), C.c_void_p(16), None, cls)
            if not n.u.RegisterClassW(C.byref(wc)): raise C.WinError(C.get_last_error())
        self.hwnd = n.u.CreateWindowExW(0, name, 'Hi-res drift detail — Open25 Calibrate',
                                      0x02CF0000, 140, 100, 1000, 650, app.hwnd, None, app.instance, None)
        def control(key, cls, text='', style=0):
            h=n.u.CreateWindowExW(0,cls,text,0x50000000|style,0,0,1,1,self.hwnd,C.c_void_p(key),app.instance,None)
            if not h: raise C.WinError(C.get_last_error())
            self.controls[key]=h;n.u.SendMessageW(h,0x30,app.font,1)
        control(51,'COMBOBOX','',0x00210003)
        for center,frequencies in self.windows:
            label=f'{frequencies[0]/1e6:.6f}–{frequencies[-1]/1e6:.6f} MHz'
            buffer=C.create_unicode_buffer(label);n.u.SendMessageW(self.controls[51],0x143,0,C.addressof(buffer))
        n.u.SendMessageW(self.controls[51],0x14E,0,0)
        control(52,'COMBOBOX','',0x00210003)
        control(53,'COMBOBOX','',0x00210003)
        for key, labels, selected in [(52,['Last 10 seconds','Last 60 seconds','Last 5 minutes'],1),
                                      (53,['Fine Hz scale','Include ±100 Hz'],0)]:
            for label in labels:
                buffer=C.create_unicode_buffer(label);n.u.SendMessageW(self.controls[key],0x143,0,C.addressof(buffer))
            n.u.SendMessageW(self.controls[key],0x14E,selected,0)
        control(56,name+'Canvas')
        self.layout();self.update()
        n.u.ShowWindow(self.hwnd,5)

    def selected(self,key):
        return self.n.u.SendMessageW(self.controls[key],0x147,0,0)

    def layout(self):
        if not self.controls:return
        n=self.n;rect=n.W.RECT();n.u.GetClientRect(self.hwnd,C.byref(rect));w,h=rect.right,rect.bottom
        positions={51:(16,16,w-412,240),52:(w-384,16,170,180),53:(w-202,16,186,180),
                   56:(16,60,w-32,max(100,h-76))}
        for key,box in positions.items():n.u.MoveWindow(self.controls[key],*box,True)

    def update(self):
        n=self.n
        self.current=self.app.detail.snapshot()
        if not self.current[0].get('active') or self.current[0]['center_hz']!=self.app.hold_control.get()[1]:self.current=({}, {})
        n.u.InvalidateRect(self.controls[56],None,False)

    def canvas_proc(self,hwnd,message,wparam,lparam):
        n=self.n
        if message in (0xF,0x318):
            rect=n.W.RECT();n.u.GetClientRect(hwnd,C.byref(rect));w,h=rect.right,rect.bottom
            if w<=0 or h<=0:return 0
            series=self.current[1] if self.current else {}
            span=(10,60,300)[max(0,self.selected(52))]
            def draw(dc):n.chart.draw_detail(dc,w,h,series,span,self.app.chart_font,
                                           self.app.config.references,self.app.config.carriers,self.selected(53)==1)
            if message==0x318:draw(wparam)
            else:
                paint=n.PAINT();dc=n.u.BeginPaint(hwnd,C.byref(paint));memory=n.g.CreateCompatibleDC(dc)
                bitmap=n.g.CreateCompatibleBitmap(dc,w,h);old=n.g.SelectObject(memory,bitmap)
                try:draw(memory);n.g.BitBlt(dc,0,0,w,h,memory,0,0,0xCC0020)
                finally:n.g.SelectObject(memory,old);n.g.DeleteObject(bitmap);n.g.DeleteDC(memory);n.u.EndPaint(hwnd,C.byref(paint))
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
                if key==51 and notification==1:
                    self.app.hold_control.request(self.windows[self.selected(51)][0])
                self.update();return 0
            if message==0x10:self.app.hold_control.release();n.u.DestroyWindow(hwnd);return 0
            if message==2:self.app.detail_window=None;return 0
        except Exception as error:self.app.error(error);return 0
        return n.u.DefWindowProcW(hwnd,message,wparam,lparam)
