"""One session's chart samples, shared by the measurement worker and GUI.

No disk writes. Older samples are condensed in place, retaining the complete
session time span without unbounded memory growth. A gap is never a zero value.
"""
import math
import threading
import time

class History:
    def __init__(self, max_points=8192):
        if max_points<16:raise ValueError("History budget must be at least 16 points")
        self.max_points=max_points
        self.lock=threading.Lock()
        self.origin=time.monotonic()
        self.end=0.0
        self.series={}

    def clear(self):
        with self.lock:
            self.origin=time.monotonic();self.end=0.0;self.series.clear()

    def add(self, group, frequency, stamp, value):
        if not math.isfinite(stamp) or (value is not None and not math.isfinite(value)):
            raise ValueError('Chart samples must be finite')
        with self.lock:
            at=max(0.0,stamp-self.origin);self.end=max(self.end,at)
            points=self.series.setdefault((group,frequency),[])
            if points:
                if at<points[-1][0] or value is None and points[-1][1] is None:return
                if at==points[-1][0] and value is not None:return
            points.append((at,value))
            if len(points)>self.max_points:
                compact=[points[0]]
                for offset in range(1,len(points)-1,4):
                    block=points[offset:min(offset+4,len(points)-1)]
                    missing=[p for p in block if p[1] is None]
                    if missing:
                        compact.append(missing[0])
                        if block[-1][1] is not None:compact.append(block[-1])
                    else:
                        low=min(block,key=lambda p:p[1]);high=max(block,key=lambda p:p[1])
                        compact.extend(sorted({low,high} if low!=high else {block[0],block[-1]}))
                compact.append(points[-1]);points[:]=compact

    def snapshot(self):
        with self.lock:
            return self.end,{key:tuple(points) for key,points in self.series.items()}


def line_segments(points, bounds, duration, low, high):
    """Map to pixels, retaining min/max per horizontal pixel and signal gaps."""
    left,top,right,bottom=bounds
    segments=[];segment=[];bucket=[];column=None
    def flush():
        if bucket:
            minimum=min(bucket,key=lambda p:p[2]);maximum=max(bucket,key=lambda p:p[2])
            chosen=sorted({minimum,maximum},key=lambda p:p[0])
            segment.extend((x,y) for _,x,y in chosen)
            bucket.clear()
    for at,value in points:
        if value is None:
            flush()
            if segment:segments.append(segment);segment=[]
            column=None;continue
        x=left+round((right-left)*at/max(duration,1))
        y=bottom-round((bottom-top)*(value-low)/(high-low))
        if x!=column:flush();column=x
        bucket.append((at,x,y))
    flush()
    if segment:segments.append(segment)
    return segments
