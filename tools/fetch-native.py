"""Fetch pinned official Windows x64 receive libraries for a local build."""
from pathlib import Path
import hashlib
import io
import json
import urllib.request
import zipfile

ROOT=Path(__file__).resolve().parents[1]
BUNDLES=[
 ('https://github.com/airspy/airspyone_host/releases/download/v1.0.10/airspy_host_tools_win32_x86_x64_v1_0_10.zip','fcf1f0e10a8377a342162d0e7e929c1221b013573f80205544d681e1f9d4a551',
  'airspy_host_tools_win32_x86_x64_v1_0_10/x64/', ['airspy.dll','libusb-1.0.dll','pthreadVC2.dll']),
 ('https://github.com/rtlsdrblog/rtl-sdr-blog/releases/download/V1.4.0/Release.zip','7ef33f1304647f65e5e0fde43637a73d54f076e91e651a3cecc4f55a17fd9815',
  'x64/',['rtlsdr.dll','msvcr100.dll'])]

def main():
 out=ROOT/'native';out.mkdir(exist_ok=True)
 for url,digest,prefix,names in BUNDLES:
  data=urllib.request.urlopen(url,timeout=60).read()
  if hashlib.sha256(data).hexdigest()!=digest:raise RuntimeError('Native download hash mismatch')
  archive=zipfile.ZipFile(io.BytesIO(data))
  for name in names:(out/name).write_bytes(archive.read(prefix+name))
 # Keep licenses and exact source locations alongside redistributable libraries.
 notices=ROOT/'tools/native-NOTICE.txt'
 (out/'NOTICE.txt').write_bytes(notices.read_bytes())
 for name,url in [('GPL-2.0.txt','https://raw.githubusercontent.com/rtlsdrblog/rtl-sdr-blog/V1.4.0/COPYING'),('LGPL-2.1.txt','https://raw.githubusercontent.com/libusb/libusb/v1.0.21/COPYING')]:
  (out/name).write_bytes(urllib.request.urlopen(url,timeout=30).read())
 manifest={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir() if p.is_file()}
 (out/'SHA256.json').write_text(json.dumps(manifest,indent=2)+'\n')
 print('Windows x64 receive libraries prepared')
if __name__=='__main__':main()
