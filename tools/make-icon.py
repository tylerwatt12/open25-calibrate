"""Render the small native radio icon into a Windows ICO without build dependencies."""
from pathlib import Path
import math
import struct

def image(size):
    pixels=bytearray()
    for y in range(size-1,-1,-1):
        for x in range(size):
            px,py=(x+.5)/size,(y+.5)/size
            # White antenna and symmetric radio-wave arcs on Windows blue.
            stem=abs(px-.5)<.028 and .40<py<.82
            dot=math.hypot(px-.5,py-.35)<.055
            feet=abs(py-.82)<.025 and abs(px-.5)<.13
            waves=False
            for r in (.16,.27,.38):
                d=math.hypot(px-.5,py-.35)
                waves|=abs(d-r)<.018 and abs(px-.5)>.55*r and .08<py<.62
            rgb=(255,255,255) if stem or dot or feet or waves else (0,105,190)
            corner=math.hypot(max(0,abs(px-.5)-.35),max(0,abs(py-.5)-.35))>.15
            pixels.extend((*rgb[::-1],0 if corner else 255))
    mask=bytes(((size+31)//32)*4*size)
    return struct.pack('<IiiHHIIiiII',40,size,size*2,1,32,0,len(pixels),0,0,0,0)+pixels+mask

root=Path(__file__).resolve().parents[1]
sizes=(16,32,48,256);blobs=[image(s) for s in sizes]
header=struct.pack('<HHH',0,1,len(sizes));entries=bytearray();offset=6+16*len(sizes)
for size,blob in zip(sizes,blobs):
    entries+=struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(blob),offset);offset+=len(blob)
(root/'assets/radio.ico').write_bytes(header+entries+b''.join(blobs))

# Blue sampling marker; blank image-list entries reserve the same column space.
pixels=bytearray()
for y in range(15,-1,-1):
    for x in range(16):
        inside=3<=x<=12 and abs(y-7.5)<(13-x)*.65
        pixels.extend((190,105,0,255 if inside else 0))
blob=struct.pack('<IiiHHIIiiII',40,16,32,1,32,0,len(pixels),0,0,0,0)+pixels+bytes(64)
(root/'assets/sampling.ico').write_bytes(struct.pack('<HHHBBBBHHII',0,1,1,16,16,0,0,1,32,len(blob),22)+blob)
