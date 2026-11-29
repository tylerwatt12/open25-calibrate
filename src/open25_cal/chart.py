"""Antialiased native Hz error plot; the History object owns all samples."""
import atexit
import numpy as np
import ctypes as C
from ctypes import wintypes as W
from .history import line_segments,chart_ticks,time_ticks
from .model import TX_LIMIT_HZ
from .view import trace_color

class BRUSH(C.Structure):
    _fields_=[('style',W.UINT),('color',W.DWORD),('hatch',C.c_size_t)]

u=C.WinDLL('user32');g=C.WinDLL('gdi32')
for dll,name,args,result in [
    (u,'FillRect',[W.HDC,C.POINTER(W.RECT),W.HBRUSH],C.c_int),
    (u,'DrawTextW',[W.HDC,W.LPCWSTR,C.c_int,C.POINTER(W.RECT),W.UINT],C.c_int),
    (g,'SelectObject',[W.HDC,W.HANDLE],W.HANDLE),
    (g,'GetStockObject',[C.c_int],W.HANDLE),
    (g,'SetTextColor',[W.HDC,W.DWORD],W.DWORD),
    (g,'SetBkMode',[W.HDC,C.c_int],C.c_int),
    (g,'CreatePen',[C.c_int,C.c_int,W.DWORD],W.HPEN),
    (g,'CreateSolidBrush',[W.DWORD],W.HBRUSH),
    (g,'ExtCreatePen',[W.DWORD,W.DWORD,C.POINTER(BRUSH),W.DWORD,C.POINTER(W.DWORD)],W.HPEN),
    (g,'DeleteObject',[W.HANDLE],W.BOOL),
    (g,'MoveToEx',[W.HDC,C.c_int,C.c_int,C.c_void_p],W.BOOL),
    (g,'LineTo',[W.HDC,C.c_int,C.c_int],W.BOOL),
]:
    fn=getattr(dll,name);fn.argtypes,fn.restype=args,result

class POINTF(C.Structure):
    _fields_=[('x',C.c_float),('y',C.c_float)]

class STARTUP(C.Structure):
    _fields_=[('version',W.UINT),('callback',C.c_void_p),('no_thread',W.BOOL),('no_codecs',W.BOOL)]

p=C.WinDLL('gdiplus')
for name,args,result in [
    ('GdiplusStartup',[C.POINTER(C.c_size_t),C.POINTER(STARTUP),C.c_void_p],C.c_int),
    ('GdiplusShutdown',[C.c_size_t],None),
    ('GdipCreateFromHDC',[W.HDC,C.POINTER(C.c_void_p)],C.c_int),
    ('GdipDeleteGraphics',[C.c_void_p],C.c_int),
    ('GdipSetSmoothingMode',[C.c_void_p,C.c_int],C.c_int),
    ('GdipSetPixelOffsetMode',[C.c_void_p,C.c_int],C.c_int),
    ('GdipCreatePen1',[W.DWORD,C.c_float,C.c_int,C.POINTER(C.c_void_p)],C.c_int),
    ('GdipSetPenDashArray',[C.c_void_p,C.POINTER(C.c_float),C.c_int],C.c_int),
    ('GdipSetPenLineJoin',[C.c_void_p,C.c_int],C.c_int),
    ('GdipDeletePen',[C.c_void_p],C.c_int),
    ('GdipDrawLines',[C.c_void_p,C.c_void_p,C.POINTER(POINTF),C.c_int],C.c_int),
    ('GdipCreateSolidFill',[W.DWORD,C.POINTER(C.c_void_p)],C.c_int),
    ('GdipFillEllipse',[C.c_void_p,C.c_void_p,C.c_float,C.c_float,C.c_float,C.c_float],C.c_int),
    ('GdipDeleteBrush',[C.c_void_p],C.c_int),
]:
    fn=getattr(p,name);fn.argtypes,fn.restype=args,result

def _ok(status):
    if status:raise OSError(f'Native chart renderer failed (GDI+ status {status})')

_token=None

def _start():
    global _token
    if _token is None:
        token=C.c_size_t();startup=STARTUP(1,None,False,False)
        _ok(p.GdiplusStartup(C.byref(token),C.byref(startup),None))
        _token=token
        atexit.register(p.GdiplusShutdown,token.value)

TARGET_COLOR=0x4C8A2A
TARGET_FILL=0xF0F8EF

def _argb(color):
    return 0xFF000000|((color&0xFF)<<16)|(color&0xFF00)|((color>>16)&0xFF)

def curves(dc,groups,series,bounds,end,low,high,alpha=255,stroke=None):
    """Antialias subpixel line geometry, retaining every measured peak and gap."""
    _start() # after the application has set its DPI awareness
    graphics=C.c_void_p();_ok(p.GdipCreateFromHDC(dc,C.byref(graphics)))
    try:
        _ok(p.GdipSetSmoothingMode(graphics,4))
        _ok(p.GdipSetPixelOffsetMode(graphics,4))
        for group,targets in groups:
            for index,target in enumerate(targets):
                segments=line_segments(series.get((group,target.hz),()),bounds,max(end,1),low,high,subpixel=True)
                if not segments:continue
                reference=group=='references';color=(_argb(trace_color(index))&0xFFFFFF)|(alpha<<24)
                pen=C.c_void_p();brush=C.c_void_p()
                _ok(p.GdipCreatePen1(color,stroke or (1.5 if reference else 2.0),2,C.byref(pen)))
                try:
                    _ok(p.GdipSetPenLineJoin(pen,2))
                    if reference:
                        dashes=(C.c_float*2)(4,3);_ok(p.GdipSetPenDashArray(pen,dashes,2))
                    for segment in segments:
                        if len(segment)>1:
                            points=np.asarray(segment,dtype=np.float32)
                            _ok(p.GdipDrawLines(graphics,pen,points.ctypes.data_as(C.POINTER(POINTF)),len(points)))
                        else:
                            if not brush.value:_ok(p.GdipCreateSolidFill(color,C.byref(brush)))
                            x,y=segment[0];_ok(p.GdipFillEllipse(graphics,brush,x-2,y-2,4,4))
                finally:
                    if brush.value:p.GdipDeleteBrush(brush)
                    p.GdipDeletePen(pen)
    finally:p.GdipDeleteGraphics(graphics)

def trace_pen(index,reference):
    color=trace_color(index)
    if not reference:return g.CreatePen(0,2,color)
    # A normal CreatePen silently makes dashed lines solid above one pixel.
    brush=BRUSH(0,color,0);dashes=(W.DWORD*2)(6,4)
    return g.ExtCreatePen(0x10207,2,C.byref(brush),2,dashes) # geometric, flat ends, user dashes

def swatch(dc,x,y,index,reference):
    pen=trace_pen(index,reference);old=g.SelectObject(dc,pen)
    background=g.SetBkMode(dc,1)
    try:
        g.MoveToEx(dc,x,y,None);g.LineTo(dc,x+26,y)
    finally:
        g.SetBkMode(dc,background);g.SelectObject(dc,old);g.DeleteObject(pen)

def elapsed_label(seconds):
    seconds=int(seconds);minutes,seconds=divmod(seconds,60)
    return f'{minutes//60}:{minutes%60:02d}:{seconds:02d}' if minutes>=60 else f'{minutes:02d}:{seconds:02d}'


def draw(dc,width,height,end,series,references,transmitters,font):
    rect=W.RECT(0,0,width,height);u.FillRect(dc,C.byref(rect),g.GetStockObject(0))
    old_font=g.SelectObject(dc,font);g.SetBkMode(dc,1)
    def text(value,box,color=0x303030,right=False,center=False):
        g.SetTextColor(dc,color);r=W.RECT(*box)
        u.DrawTextW(dc,value,-1,C.byref(r),0x8824|(1 if center else 2 if right else 0))
    def line(x0,y0,x1,y1):g.MoveToEx(dc,x0,y0,None);g.LineTo(dc,x1,y1)
    left=8;right=width-16;plot_top=34;plot_bottom=max(plot_top+20,height-30)
    bounds=(left+70,plot_top,right,plot_bottom)
    text('Frequency error · Hz',(left,2,left+240,24))
    text(f'Target ±{TX_LIMIT_HZ:g} Hz',(left+240,2,left+380,24),TARGET_COLOR)
    groups=[('references',references),('transmitters',transmitters)]
    values=[value for group,targets in groups for target in targets
            for _,value in series.get((group,target.hz),()) if value is not None]
    low,high,ticks=chart_ticks(values,plot_bottom-plot_top,TX_LIMIT_HZ)
    def y_at(value):return plot_bottom-round((plot_bottom-plot_top)*(value-low)/(high-low))
    band=W.RECT(bounds[0],y_at(TX_LIMIT_HZ),right,y_at(-TX_LIMIT_HZ))
    brush=g.CreateSolidBrush(TARGET_FILL);u.FillRect(dc,C.byref(band),brush);g.DeleteObject(brush)
    grid=g.CreatePen(0,1,0xEBE8E4);old_pen=g.SelectObject(dc,grid)
    for value in ticks:
        if value not in (-TX_LIMIT_HZ,0,TX_LIMIT_HZ):
            y=y_at(value);line(bounds[0],y,right,y)
    for at in time_ticks(end,right-bounds[0]):
        x=bounds[0]+round((right-bounds[0])*at/max(end,1))
        line(x,plot_top,x,plot_bottom)
        if at==end and end>0:
            text(elapsed_label(at),(x-84,plot_bottom+7,x,height),0x706050,True)
        else:
            text(elapsed_label(at),(x-42,plot_bottom+7,x+42,height),0x706050,center=True)
    line(bounds[0],plot_bottom,right,plot_bottom)
    g.SelectObject(dc,old_pen);g.DeleteObject(grid)
    for value in sorted(set(ticks+[-TX_LIMIT_HZ,0,TX_LIMIT_HZ])):
        y=y_at(value)
        target=value in (-TX_LIMIT_HZ,TX_LIMIT_HZ)
        if value not in (-TX_LIMIT_HZ,0,TX_LIMIT_HZ) and any(abs(y-y_at(v))<18 for v in (-TX_LIMIT_HZ,0,TX_LIMIT_HZ)):
            continue
        if target and abs(y-y_at(0))<18:continue
        text('0' if value==0 else f'{value:+,.0f}',(left,y-10,bounds[0]-10,y+10),TARGET_COLOR if target else 0x706050,True)
    for value in (-TX_LIMIT_HZ,TX_LIMIT_HZ):
        pen=g.CreatePen(0,1,TARGET_COLOR);old_pen=g.SelectObject(dc,pen)
        line(bounds[0],y_at(value),right,y_at(value))
        g.SelectObject(dc,old_pen);g.DeleteObject(pen)
    zero=g.CreatePen(0,1,0x9C897B);old_pen=g.SelectObject(dc,zero)
    line(bounds[0],y_at(0),right,y_at(0))
    g.SelectObject(dc,old_pen);g.DeleteObject(zero)
    if values:curves(dc,groups,series,bounds,end,low,high)
    else:text('Waiting for readings',(bounds[0]+12,y_at(0)+8,right,y_at(0)+28),0x808080)
    g.SelectObject(dc,old_font)


def draw_detail(dc,width,height,series,span,font,references,transmitters,full_scale=False):
    """All held signals on one shared time/Hz scale, with table-matched colors."""
    import math
    from .detail import average
    rect=W.RECT(0,0,width,height);u.FillRect(dc,C.byref(rect),g.GetStockObject(0))
    old_font=g.SelectObject(dc,font);g.SetBkMode(dc,1)
    def text(value,box,color=0x605040,right=False):
        g.SetTextColor(dc,color);r=W.RECT(*box)
        u.DrawTextW(dc,value,-1,C.byref(r),0x8824|(2 if right else 0))
    left=86;right=width-20;top=24;bottom=height-32
    groups=[('references',references),('transmitters',transmitters)]
    keys=[(group,t.hz) for group,targets in groups for t in targets if (group,t.hz) in series]
    end=max((series[key][-1][0] for key in keys if series[key]),default=0)
    first=min((series[key][0][0] for key in keys if series[key]),default=0)
    start=max(first,end-span);duration=max(1,end-start)
    raw={key:[(t-start,v) for t,v in series[key] if t>=start] for key in keys}
    smoothed={key:[(t-start,v) for t,v in average([(t,v) for t,v in series[key] if t>=start-.5]) if t>=start] for key in keys}
    values=[v for points in list(raw.values())+list(smoothed.values()) for _,v in points if v is not None]
    if full_scale:low,high,ticks=chart_ticks(values,bottom-top)
    else:
        lo=min(values,default=-.5);hi=max(values,default=.5)
        pad=max(.25,(hi-lo)*.15);lo-=pad;hi+=pad
        desired=(hi-lo)/max(2,min(7,(bottom-top)//40))
        magnitude=10**math.floor(math.log10(desired))
        step=next(x*magnitude for x in (1,2,2.5,5,10) if x*magnitude>=desired)
        low=math.floor(lo/step)*step;high=math.ceil(hi/step)*step
        ticks=[low+i*step for i in range(round((high-low)/step)+1)]
    def y(v):return bottom-round((bottom-top)*(v-low)/(high-low))
    def line(x0,y0,x1,y1):g.MoveToEx(dc,x0,y0,None);g.LineTo(dc,x1,y1)
    band=W.RECT(left,max(top,y(min(high,100))),right,min(bottom,y(max(low,-100))))
    if band.bottom>band.top:
        brush=g.CreateSolidBrush(TARGET_FILL);u.FillRect(dc,C.byref(band),brush);g.DeleteObject(brush)
    pen=g.CreatePen(0,1,0xE8E8E8);old_pen=g.SelectObject(dc,pen)
    for v in ticks:
        line(left,y(v),right,y(v));text(f'{v:+.2f}',(0,y(v)-10,left-10,y(v)+10),right=True)
    for i in range(5):
        at=duration*i/4;x=left+round((right-left)*i/4)
        line(x,top,x,bottom)
        label=f'{at-duration:.1f} s' if i<4 else 'Latest'
        text(label,(x-40 if i else x,bottom+7,min(width,x+45),height),right=i==4)
    g.SelectObject(dc,old_pen);g.DeleteObject(pen)
    for v in (-100,100):
        if low<=v<=high:
            pen=g.CreatePen(0,1,TARGET_COLOR);old_pen=g.SelectObject(dc,pen)
            line(left,y(v),right,y(v));g.SelectObject(dc,old_pen);g.DeleteObject(pen)
    text('Hz',(12,0,70,22),0x303030)
    curves(dc,groups,raw,(left,top,right,bottom),duration,low,high,75,1)
    curves(dc,groups,smoothed,(left,top,right,bottom),duration,low,high,255,2)
    g.SelectObject(dc,old_font)
