"""Native GDI drift plots; the History object owns all samples."""
import ctypes as C
from ctypes import wintypes as W
from .history import line_segments

u=C.WinDLL('user32');g=C.WinDLL('gdi32')
for dll,name,args,result in [
    (u,'FillRect',[W.HDC,C.POINTER(W.RECT),W.HBRUSH],C.c_int),
    (u,'DrawTextW',[W.HDC,W.LPCWSTR,C.c_int,C.POINTER(W.RECT),W.UINT],C.c_int),
    (g,'SelectObject',[W.HDC,W.HANDLE],W.HANDLE),
    (g,'GetStockObject',[C.c_int],W.HANDLE),
    (g,'SetTextColor',[W.HDC,W.DWORD],W.DWORD),
    (g,'SetBkMode',[W.HDC,C.c_int],C.c_int),
    (g,'CreatePen',[C.c_int,C.c_int,W.DWORD],W.HPEN),
    (g,'DeleteObject',[W.HANDLE],W.BOOL),
    (g,'MoveToEx',[W.HDC,C.c_int,C.c_int,C.c_void_p],W.BOOL),
    (g,'LineTo',[W.HDC,C.c_int,C.c_int],W.BOOL),
    (g,'Polyline',[W.HDC,C.POINTER(W.POINT),C.c_int],W.BOOL),
    (g,'Ellipse',[W.HDC,C.c_int,C.c_int,C.c_int,C.c_int],W.BOOL),
]:
    fn=getattr(dll,name);fn.argtypes,fn.restype=args,result

PALETTE=(0xC56B00,0x397C12,0x0082D3,0xA3498E,0x9B9C00,0x5757C9)

def elapsed_label(seconds):
    seconds=int(seconds);minutes,seconds=divmod(seconds,60)
    return f'{minutes//60}:{minutes%60:02d}:{seconds:02d}' if minutes>=60 else f'{minutes:02d}:{seconds:02d}'


def draw(dc,width,height,end,series,references,transmitters,font):
    rect=W.RECT(0,0,width,height);u.FillRect(dc,C.byref(rect),g.GetStockObject(0))
    old_font=g.SelectObject(dc,font);g.SetBkMode(dc,1)
    def text(value,box,color=0x303030,right=False):
        g.SetTextColor(dc,color);r=W.RECT(*box)
        u.DrawTextW(dc,value,-1,C.byref(r),0x8824|(2 if right else 0))
    def line(x0,y0,x1,y1):g.MoveToEx(dc,x0,y0,None);g.LineTo(dc,x1,y1)
    for index,(group,title,targets) in enumerate([
        ('references','References · PPM',references),
        ('transmitters','TX error · PPM',transmitters)]):
        left=index*width//2+8;right=(index+1)*width//2-8
        text(title,(left,0,right,20))
        legend_rows=max(1,(len(targets)+2)//3)
        plot_top=36+18*legend_rows;plot_bottom=max(plot_top+20,height-23)
        bounds=(left+70,plot_top,right-8,plot_bottom)
        values=[value for target in targets for _,value in series.get((group,target.hz),()) if value is not None]
        low,high=(min(values),max(values)) if values else (-.01,.01)
        pad=max((high-low)*.1,.005);low-=pad;high+=pad
        grid=g.CreatePen(0,1,0xDDDDDD);old_pen=g.SelectObject(dc,grid)
        for fraction in (0,.5,1):
            y=round(plot_top+(plot_bottom-plot_top)*fraction)
            line(bounds[0],y,bounds[2],y)
            text(f'{high-(high-low)*fraction:+.4f}',(left,y-9,left+64,y+9),0x606060,True)
        line(bounds[0],plot_top,bounds[0],plot_bottom)
        text('00:00',(bounds[0],plot_bottom+2,bounds[0]+80,height),0x606060)
        text(elapsed_label(end),(right-100,plot_bottom+2,right,height),0x606060,True)
        g.SelectObject(dc,old_pen);g.DeleteObject(grid)
        for i,target in enumerate(targets):
            color=PALETTE[i%len(PALETTE)]
            points=series.get((group,target.hz),())
            has_values=any(value is not None for _,value in points)
            pen=g.CreatePen(0,2,color);old_pen=g.SelectObject(dc,pen)
            x=left+(i%3)*(right-left)//3;y=26+(i//3)*18
            line(x,y+7,x+12,y+7)
            text(f'{target.hz/1e6:.5f}',(x+17,y,right if i%3==2 else x+(right-left)//3,y+17),color if has_values else 0x808080)
            for segment in line_segments(points,bounds,max(end,1),low,high):
                if len(segment)>1:
                    data=(W.POINT*len(segment))(*(W.POINT(x,y) for x,y in segment))
                    g.Polyline(dc,data,len(data))
                elif segment:
                    x,y=segment[0];g.Ellipse(dc,x-2,y-2,x+2,y+2)
            g.SelectObject(dc,old_pen);g.DeleteObject(pen)
        if not values:text('Collecting…',(bounds[0]+8,plot_top+8,right,plot_top+30),0x808080)
    g.SelectObject(dc,old_font)
