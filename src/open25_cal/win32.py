"""Native Win32 window and common controls. No terminal or GUI toolkit."""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
import copy
import os
from pathlib import Path
import queue
import sys
import threading
import uuid
from . import config as settings, receivers, engine
from .view import COLUMNS, cells, row_status, GREEN, ORANGE, GRAY, TEXT
from .history import History
from .detail import Control, Detail
from . import chart

if sys.platform != 'win32':
    raise OSError('Open25 SDR Calibrate requires Windows')

u = C.WinDLL('user32', use_last_error=True)
k = C.WinDLL('kernel32', use_last_error=True)
g = C.WinDLL('gdi32', use_last_error=True)
common = C.WinDLL('comctl32', use_last_error=True)
dialog = C.WinDLL('comdlg32', use_last_error=True)
LRESULT = C.c_ssize_t
WPARAM = C.c_size_t
LPARAM = C.c_ssize_t
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, WPARAM, LPARAM)

class PAINT(C.Structure):
    _fields_=[('dc',W.HDC),('erase',W.BOOL),('rect',W.RECT),('restore',W.BOOL),('update',W.BOOL),('reserved',C.c_byte*32)]

class WNDCLASS(C.Structure):
    _fields_ = [('style', W.UINT), ('proc', WNDPROC), ('class_extra', C.c_int), ('window_extra', C.c_int),
                ('instance', W.HINSTANCE), ('icon', W.HICON), ('cursor', W.HANDLE),
                ('background', W.HBRUSH), ('menu', W.LPCWSTR), ('name', W.LPCWSTR)]
class COLUMN(C.Structure):
    _fields_ = [('mask', W.UINT), ('fmt', C.c_int), ('width', C.c_int), ('text', W.LPWSTR),
                ('max_text', C.c_int), ('subitem', C.c_int)]
class ITEM(C.Structure):
    _fields_ = [('mask', W.UINT), ('item', C.c_int), ('subitem', C.c_int), ('state', W.UINT),
                ('state_mask', W.UINT), ('text', W.LPWSTR), ('max_text', C.c_int), ('image', C.c_int),
                ('param', LPARAM), ('indent', C.c_int)]
class HEADER(C.Structure):
    _fields_ = [('hwnd', W.HWND), ('id', WPARAM), ('code', C.c_int)]
class CUSTOMDRAW(C.Structure):
    _fields_ = [('header', HEADER), ('stage', W.DWORD), ('dc', W.HDC), ('rect', W.RECT),
                ('item', WPARAM), ('state', W.UINT), ('param', LPARAM)]
class LISTDRAW(C.Structure):
    _fields_ = [('draw', CUSTOMDRAW), ('text_color', W.DWORD), ('background', W.DWORD), ('subitem', C.c_int)]

class TOOL(C.Structure):
    _fields_=[('size',W.UINT),('flags',W.UINT),('hwnd',W.HWND),('id',WPARAM),('rect',W.RECT),
              ('instance',W.HINSTANCE),('text',W.LPWSTR),('param',LPARAM),('reserved',C.c_void_p)]
class TIP(C.Structure):
    _fields_=[('header',HEADER),('text',W.LPWSTR),('buffer',W.WCHAR*80),('instance',W.HINSTANCE),('flags',W.UINT),('param',LPARAM)]
class HIT(C.Structure):
    _fields_=[('point',W.POINT),('flags',W.UINT),('item',C.c_int),('subitem',C.c_int),('group',C.c_int)]

class OPENFILE(C.Structure):
    _fields_ = [('size', W.DWORD), ('owner', W.HWND), ('instance', W.HINSTANCE), ('filter', W.LPCWSTR),
                ('custom_filter', W.LPWSTR), ('max_custom', W.DWORD), ('filter_index', W.DWORD),
                ('file', W.LPWSTR), ('max_file', W.DWORD), ('title_file', W.LPWSTR), ('max_title', W.DWORD),
                ('initial_dir', W.LPCWSTR), ('title', W.LPCWSTR), ('flags', W.DWORD),
                ('file_offset', W.WORD), ('file_extension', W.WORD), ('default_ext', W.LPCWSTR),
                ('custom', LPARAM), ('hook', C.c_void_p), ('template', W.LPCWSTR), ('reserved', C.c_void_p),
                ('reserved_word', W.DWORD), ('flags_ex', W.DWORD)]

# Explicit pointer-width signatures: Python's default c_int truncates HWNDs.
for dll, name, args, result in [
    (u,'CreateWindowExW',[W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,W.HMENU,W.HINSTANCE,C.c_void_p],W.HWND),
    (u,'DefWindowProcW',[W.HWND,W.UINT,WPARAM,LPARAM],LRESULT),
    (u,'SendMessageW',[W.HWND,W.UINT,WPARAM,LPARAM],LRESULT),
    (u,'RegisterClassW',[C.POINTER(WNDCLASS)],W.ATOM),
    (u,'SetWindowTextW',[W.HWND,W.LPCWSTR],W.BOOL),
    (u,'GetWindowTextW',[W.HWND,W.LPWSTR,C.c_int],C.c_int),
    (u,'GetWindowTextLengthW',[W.HWND],C.c_int),
    (u,'MoveWindow',[W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.BOOL],W.BOOL),
    (u,'EnableWindow',[W.HWND,W.BOOL],W.BOOL),
    (u,'DestroyWindow',[W.HWND],W.BOOL),
    (u,'ShowWindow',[W.HWND,C.c_int],W.BOOL),
    (u,'GetClientRect',[W.HWND,C.POINTER(W.RECT)],W.BOOL),
    (u,'MessageBoxW',[W.HWND,W.LPCWSTR,W.LPCWSTR,W.UINT],C.c_int),
    (u,'SetTimer',[W.HWND,WPARAM,W.UINT,C.c_void_p],WPARAM),
    (u,'KillTimer',[W.HWND,WPARAM],W.BOOL),
    (u,'GetMessageW',[C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT],W.BOOL),
    (u,'TranslateMessage',[C.POINTER(W.MSG)],W.BOOL),
    (u,'DispatchMessageW',[C.POINTER(W.MSG)],LRESULT),
    (u,'IsDialogMessageW',[W.HWND,C.POINTER(W.MSG)],W.BOOL),
    (u,'GetCursorPos',[C.POINTER(W.POINT)],W.BOOL),
    (u,'ScreenToClient',[W.HWND,C.POINTER(W.POINT)],W.BOOL),
    (u,'CheckMenuItem',[W.HMENU,W.UINT,W.UINT],W.DWORD),
    (common,'ImageList_Create',[C.c_int,C.c_int,W.UINT,C.c_int,C.c_int],W.HANDLE),
    (common,'ImageList_ReplaceIcon',[W.HANDLE,C.c_int,W.HICON],C.c_int),
    (common,'ImageList_Destroy',[W.HANDLE],W.BOOL),
    (u,'CreateMenu',[],W.HMENU),
    (u,'CreatePopupMenu',[],W.HMENU),
    (u,'AppendMenuW',[W.HMENU,W.UINT,WPARAM,W.LPCWSTR],W.BOOL),
    (u,'SetMenu',[W.HWND,W.HMENU],W.BOOL),
    (u,'EnableMenuItem',[W.HMENU,W.UINT,W.UINT],W.BOOL),
    (u,'DrawMenuBar',[W.HWND],W.BOOL),
    (u,'GetDlgCtrlID',[W.HWND],C.c_int),
    (u,'GetSysColorBrush',[C.c_int],W.HBRUSH),
    (u,'LoadImageW',[W.HINSTANCE,W.LPCWSTR,W.UINT,C.c_int,C.c_int,W.UINT],W.HANDLE),
    (u,'DestroyIcon',[W.HICON],W.BOOL),
    (g,'SetTextColor',[W.HDC,W.DWORD],W.DWORD),
    (g,'SetBkMode',[W.HDC,C.c_int],C.c_int),
    (u,'BeginPaint',[W.HWND,C.POINTER(PAINT)],W.HDC),
    (u,'EndPaint',[W.HWND,C.POINTER(PAINT)],W.BOOL),
    (u,'InvalidateRect',[W.HWND,C.c_void_p,W.BOOL],W.BOOL),
    (u,'SystemParametersInfoW',[W.UINT,W.UINT,C.c_void_p,W.UINT],W.BOOL),
    (g,'CreateCompatibleDC',[W.HDC],W.HDC),
    (g,'CreateCompatibleBitmap',[W.HDC,C.c_int,C.c_int],W.HBITMAP),
    (g,'SelectObject',[W.HDC,W.HANDLE],W.HANDLE),
    (g,'DeleteDC',[W.HDC],W.BOOL),
    (g,'BitBlt',[W.HDC,C.c_int,C.c_int,C.c_int,C.c_int,W.HDC,C.c_int,C.c_int,W.DWORD],W.BOOL),
    (u,'LoadCursorW'  ,[W.HINSTANCE,C.c_void_p],W.HANDLE),
    (k,'GetModuleHandleW',[W.LPCWSTR],W.HMODULE),
    (g,'GetStockObject',[C.c_int],W.HANDLE),
    (g,'DeleteObject',[W.HANDLE],W.BOOL),
    (g,'CreateFontW',[C.c_int]*5+[W.DWORD]*8+[W.LPCWSTR],W.HANDLE),
    (dialog,'GetOpenFileNameW',[C.POINTER(OPENFILE)],W.BOOL),
    (dialog,'GetSaveFileNameW',[C.POINTER(OPENFILE)],W.BOOL),
]:
    fn=getattr(dll,name);fn.argtypes,fn.restype=args,result

def window_text(hwnd):
    buf=C.create_unicode_buffer(u.GetWindowTextLengthW(hwnd)+1)
    u.GetWindowTextW(hwnd,buf,len(buf));return buf.value


def set_window_text(hwnd,value):
    value=str(value)
    if window_text(hwnd)!=value:u.SetWindowTextW(hwnd,value)


class App:
    def __init__(self, path=None, visible=True, discover=True):
        common.InitCommonControls()
        self.path = Path(path) if path else Path(os.environ['LOCALAPPDATA'])/'Open25'/'SDRCalibrate'/'calibration.conf'
        self.config = settings.Config()
        self.dirty = False
        self.worker = None
        self.stop = threading.Event()
        self.reports = queue.Queue(maxsize=1)
        self.report = None
        self.closing = False
        self.controls = {}
        self.devices = []
        self.rate_choices = [None]
        self.supported_rates = None
        self.auto_rate = None
        self.rate_query_error = None
        self.cell_values = {}
        self.display_rows = {}
        self.show_history = True
        self.tips = {}
        self.error_text = None
        self.history=History()
        self.hold_control=Control()
        self.detail=Detail()
        self.detail_window=None
        self.instance = k.GetModuleHandleW(None)
        self.proc = WNDPROC(self.window_proc)
        self.class_name = 'Open25SDRCalibrate'+uuid.uuid4().hex
        icon_path=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[2]))/'assets/radio.ico'
        self.icon=u.LoadImageW(None,str(icon_path),1,32,32,0x10)
        wc = WNDCLASS(0,self.proc,0,0,self.instance,self.icon,u.LoadCursorW(None,C.c_void_p(32512)),C.c_void_p(16),None,self.class_name)
        if not u.RegisterClassW(C.byref(wc)): raise C.WinError(C.get_last_error())
        work=W.RECT();u.SystemParametersInfoW(0x30,0,C.byref(work),0)
        initial_height=min(960,max(720,work.bottom-work.top-40))
        self.hwnd=u.CreateWindowExW(0,self.class_name,'Open25 SDR Calibrate',0x02CF0000,
                                    100,40,1160,initial_height,None,None,self.instance,None)
        if not self.hwnd: raise C.WinError(C.get_last_error())
        self.menu=u.CreateMenu();file_menu=u.CreatePopupMenu();view_menu=u.CreatePopupMenu();help_menu=u.CreatePopupMenu()
        for key,label in [(1001,'Open…\tCtrl+O'),(1002,'Save\tCtrl+S'),(1003,'Save as…\tCtrl+Shift+S'),(1004,'Exit')]:
            u.AppendMenuW(file_menu,0,key,label)
        u.AppendMenuW(view_menu,8,1006,'Drift history')
        u.AppendMenuW(view_menu,0,1008,'Hi-res drift detail')
        u.AppendMenuW(help_menu,0,1007,'Symbols')
        u.AppendMenuW(help_menu,0,1005,'About')
        u.AppendMenuW(self.menu,0x10,file_menu,'File');u.AppendMenuW(self.menu,0x10,view_menu,'View');u.AppendMenuW(self.menu,0x10,help_menu,'Help')
        u.SetMenu(self.hwnd,self.menu)
        self.bold=g.CreateFontW(-17,0,0,0,600,0,0,0,1,0,0,0,0,'Segoe UI')
        self.chart_font=g.CreateFontW(-14,0,0,0,400,0,0,0,1,0,0,5,0,'Segoe UI')
        self.font=g.CreateFontW(-16,0,0,0,400,0,0,0,1,0,0,0,0,'Segoe UI')
        def control(key,cls,text='',style=0,parent=None,exstyle=0):
            if cls=='STATIC':style|=0x100 # receive mouse events for native hover tips
            h=u.CreateWindowExW(exstyle,cls,text,0x54000000|style,0,0,1,1,
                                self.hwnd if parent is None else parent,C.c_void_p(key),self.instance,None)
            if not h: raise C.WinError(C.get_last_error())
            self.controls[key]=h;u.SendMessageW(h,0x30,self.font,1)
        control(1,'STATIC','Receiver')
        control(2,'COMBOBOX','',0x00210003)
        control(11,'STATIC','MSPS')
        control(12,'COMBOBOX','',0x00210003)
        control(3,'BUTTON','Refresh',0x10000)
        control(4,'STATIC','Gain')
        control(5,'EDIT','14',0x00810080)
        control(6,'STATIC','Start PPM')
        control(7,'EDIT','0.0000',0x00810080)
        control(8,'BUTTON','Start',0x10000)
        control(9,'BUTTON','Stop',0x10000)
        control(19,'BUTTON','',7)
        control(14,'STATIC','— PPM')
        u.SendMessageW(self.controls[14],0x30,self.bold,1)
        control(17,'STATIC','Stopped')
        control(18,'STATIC','Spread — / 25 Hz')
        u.SendMessageW(self.controls[17],0x30,self.bold,1)
        control(15,'STATIC','Average: 90 s')
        self.images=common.ImageList_Create(16,16,0x20,2,0)
        sampling_icon=u.LoadImageW(None,str(icon_path.with_name('sampling.ico')),1,16,16,0x10)
        if not sampling_icon:raise C.WinError(C.get_last_error())
        common.ImageList_ReplaceIcon(self.images,-1,sampling_icon);u.DestroyIcon(sampling_icon)
        for base,title in [(20,'Reference controls'),(30,'Transmitters · ±100 Hz')]:
            control(base,'BUTTON',title,7)
            u.SendMessageW(self.controls[base],0x30,self.bold,1)
            control(base+1,'EDIT','',0x00810080)
            control(base+2,'BUTTON','Add MHz',0x10000)
            control(base+3,'BUTTON','Remove',0x10000)
            control(base+5,'COMBOBOX','',0x00210003)
            for label in ('PPM','Hz'):
                buffer=C.create_unicode_buffer(label);u.SendMessageW(self.controls[base+5],0x143,0,C.addressof(buffer))
            u.SendMessageW(self.controls[base+5],0x14E,0 if base==20 else 1,0)
            control(base+4,'SysListView32','',0x0081004D)
            u.SendMessageW(self.controls[base+4],0x1003,1,self.images)
            u.SendMessageW(self.controls[base+4],0x1036,0,0x10021) # gridlines, full-row select, double-buffer
            for i,label in enumerate(COLUMNS):
                if base==30 and i==4:label='Adjust'
                c=COLUMN(7,0,(170,160,160,160,140)[i],label,0,i)
                u.SendMessageW(self.controls[base+4],0x1061,i,C.addressof(c))
            header=u.SendMessageW(self.controls[base+4],0x101F,0,0)
            u.SendMessageW(header,0x30,self.bold,1)
        self.chart_proc_ref=WNDPROC(self.chart_proc)
        chart_class=self.class_name+'Chart'
        chart_wc=WNDCLASS(3,self.chart_proc_ref,0,0,self.instance,None,u.LoadCursorW(None,C.c_void_p(32512)),C.c_void_p(6),None,chart_class)
        if not u.RegisterClassW(C.byref(chart_wc)):raise C.WinError(C.get_last_error())
        control(40,'BUTTON','Drift · session · Hz',7)
        u.SendMessageW(self.controls[40],0x30,self.bold,1)
        control(41,chart_class,'',0x02000000,exstyle=0x10000) # clip children; tab into header button
        control(42,'BUTTON','Clear',0x10000,parent=self.controls[41])
        control(43,'BUTTON','Hi-res hold',0x10000,parent=self.controls[41])
        control(44,'BUTTON','Drift detail…',0x10000,parent=self.controls[41])
        self.tooltip=u.CreateWindowExW(8,'tooltips_class32',None,0x80000003,0,0,0,0,self.hwnd,None,self.instance,None)
        u.SendMessageW(self.tooltip,0x418,0,320)
        for key,tip in [(14,'Correction applied numerically to TX readings.'),
                        (12,'Samples per second, in millions. Stop reception before changing.'),
                        (17,'Stable: recent SDR repeatability is within 25 Hz; monitoring continues.'),
                        (18,'Recent correction spread, scaled to the highest TX frequency.'),
                        (15,'Rolling 90-second averages. Sync BER uses P25 sync bits only.'),
                        (25,'Reference table units: SDR correction. The chart shows error after correction.'),
                        (35,'Transmitter table units. The chart always uses Hz.'),
                        (43,'Hold the band the tuner is receiving now. The detail chart shows every listed reference and transmitter in that window. Resume scanning to visit all frequencies again.'),
                        (44,'Open the separate detailed drift chart. Freeze chart pauses only its display; measurements keep running.'),
                        (40,'Frequency error after SDR correction. Green band: TX target within ±100 Hz. Zero is on frequency; positive is high, negative is low. Dashed references; solid transmitters. Colors match the table swatches.')]:
            self.add_tip(self.controls[key],tip)
        for base in (20,30):
            self.add_tip(self.controls[base+4],base+4)
            self.add_tip(u.SendMessageW(self.controls[base+4],0x101F,0,0),'Last capture and rolling 90-second average. Sync BER: P25 sync bits only.')
        if self.path.exists():
            try:self.config=settings.load(self.path)
            except Exception as e:self.error(e)
        self.load_fields();self.dirty=False;self.file_label();self.render_lists();self.layout();self.enable(False)
        u.SetTimer(self.hwnd,1,100,None)
        if visible:u.ShowWindow(self.hwnd,5)
        if discover:self.refresh()

    def text(self,key):return window_text(self.controls[key])
    def set_text(self,key,text):set_window_text(self.controls[key],text)
    def error(self,error): u.MessageBoxW(self.hwnd,str(error),'Open25 SDR Calibrate',0x10)

    def load_fields(self):
        dirty=self.dirty
        self.set_text(5,f'{self.config.gain:g}');self.set_text(7,f'{self.config.ppm:.6f}')
        self.render_rates(self.config.sample_rate)
        self.dirty=dirty;self.file_label()

    def file_label(self): u.SetWindowTextW(self.hwnd,'Open25 SDR Calibrate — '+self.path.name+(' *' if self.dirty else ''))

    def read_fields(self):
        c=copy.deepcopy(self.config);c.gain=float(self.text(5));c.ppm=float(self.text(7))
        c.sample_rate=self.selected_rate();c.validate()
        return c

    def selected_rate(self):
        index=u.SendMessageW(self.controls[12],0x147,0,0)
        return self.rate_choices[index] if 0<=index<len(self.rate_choices) else None

    def render_rates(self,desired):
        rates=self.supported_rates or []
        self.rate_choices=[None]+rates
        unavailable=desired is not None and desired not in rates
        if unavailable:self.rate_choices.append(desired)
        h=self.controls[12];u.SendMessageW(h,0x14B,0,0)
        for rate in self.rate_choices:
            label=(f'Auto ({self.auto_rate/1e6:g})' if self.auto_rate else 'Auto') if rate is None else f'{rate/1e6:g}'
            if rate is not None and rate not in rates:label+=' (saved)'
            buffer=C.create_unicode_buffer(label);u.SendMessageW(h,0x143,0,C.addressof(buffer))
        u.SendMessageW(h,0x14E,self.rate_choices.index(desired),0)
        tip='Millions of samples per second. A higher rate receives a wider range of frequencies together and uses more USB and CPU capacity. Auto keeps the receiver default. Stop before changing; Save keeps your choice.'
        if unavailable and self.supported_rates is not None:
            tip='The saved rate is unavailable on this receiver. Choose Auto or a listed rate. '+tip
        if self.rate_query_error:tip=self.rate_query_error+' '+tip
        self.tips[h]=tip

    def update_rates(self):
        if self.worker is not None:return
        desired=self.selected_rate();index=u.SendMessageW(self.controls[2],0x147,0,0)
        self.supported_rates=None;self.auto_rate=None;self.rate_query_error=None
        if 0<=index<len(self.devices):
            selected=self.devices[index]
            try:
                self.supported_rates=receivers.sample_rates(selected,desired)
                self.auto_rate=min(self.supported_rates) if selected['kind']=='airspy' else 2400000
            except (OSError,RuntimeError,ValueError) as error:
                self.rate_query_error=f'Could not read receiver rates: {error}. Stop other receiver programs and click Refresh.'
        self.render_rates(desired)

    def file_dialog(self,save=False):
        buf=C.create_unicode_buffer(str(self.path),32768)
        of=OPENFILE();of.size=C.sizeof(of);of.owner=self.hwnd
        of.filter='Calibration settings\0*.conf\0All files\0*.*\0\0';of.file=C.cast(buf,W.LPWSTR);of.max_file=len(buf)
        of.default_ext='conf';of.flags=0x80000|0x800| (2 if save else 0x1000)
        fn=dialog.GetSaveFileNameW if save else dialog.GetOpenFileNameW
        return Path(buf.value) if fn(C.byref(of)) else None

    def confirm_dirty(self):
        if not self.dirty:return True
        choice=u.MessageBoxW(self.hwnd,'Save changes to calibration.conf?','Open25 SDR Calibrate',3)
        if choice==2:return False
        if choice==6:
            try:self.save()
            except Exception as e:self.error(e);return False
        return True

    def save(self,path=None):
        c=self.read_fields();path=path or self.path;settings.save(path,c)
        self.config=c;self.path=path;self.dirty=False;self.file_label()

    def refresh(self):
        selected=self.text(2)
        self.devices,errors=receivers.devices()
        h=self.controls[2];u.SendMessageW(h,0x14B,0,0)
        for d in self.devices:
            b=C.create_unicode_buffer(d['label']);u.SendMessageW(h,0x143,0,C.addressof(b))
        index=next((i for i,d in enumerate(self.devices) if d['label']==selected),0)
        u.SendMessageW(h,0x14E,index,0)
        self.update_rates()
        self.error_text=None if self.devices else 'No receiver. '+ ' | '.join(errors)
        self.set_text(17,'Ready' if self.devices else 'No receiver')
        self.tips[self.controls[17]]=self.error_text or 'Start to measure references and transmitters.'

    def edit_frequency(self,group,base,remove=False):
        if self.worker is not None:return
        if remove:
            index=u.SendMessageW(self.controls[base+4],0x100C,-1,2)
            if index<0:return
            getattr(self.config,group).pop(index)
        else:
            self.config.add(group,self.text(base+1).strip());self.set_text(base+1,'')
        self.dirty=True;self.file_label();self.report=None;self.render_lists()

    def render_lists(self):
        resized=False
        for base,group in [(20,'references'),(30,'carriers')]:
            rows=self.report['references' if group=='references' else 'transmitters'] if self.report else [{'known_hz':t.hz} for t in getattr(self.config,group)]
            h=self.controls[base+4]
            count=u.SendMessageW(h,0x1004,0,0)
            if count!=len(rows):
                resized=True
                u.SendMessageW(h,0x1009,0,0)
                for i in range(len(rows)):
                    it=ITEM();it.item=i;u.SendMessageW(h,0x104D,0,C.addressof(it))
            elapsed=self.report['elapsed_seconds'] if self.report else 0
            ready=self.report['stability']['ready'] if self.report else False
            self.display_rows[base+4]=rows
            unit='PPM' if u.SendMessageW(self.controls[base+5],0x147,0,0)==0 else 'Hz'
            self.cell_values[base+4]=[cells(row,group=='references',elapsed,ready,unit) for row in rows]
            for i,values in enumerate(self.cell_values[base+4]):
                it=ITEM();it.mask=2;it.item=i
                it.image=0 if self.report and rows[i]['known_hz'] in self.report.get('sampling_frequency_hz',[]) else -2
                u.SendMessageW(h,0x104C,0,C.addressof(it))
                for j,value in enumerate(values):
                    it=ITEM();it.item=i;it.subitem=j;it.text=value
                    u.SendMessageW(h,0x1074,i,C.addressof(it))
        if resized:self.layout()

    def enable(self,running):
        for key in (2,3,5,7,8,12,21,22,23,31,32,33):u.EnableWindow(self.controls[key],not running)
        u.EnableWindow(self.controls[9],running)
        u.EnableWindow(self.controls[43],running)
        for key in (1001,1002,1003):u.EnableMenuItem(self.menu,key,1 if running else 0)
        u.DrawMenuBar(self.hwnd)

    def start(self):
        if self.worker is not None:return
        config=self.read_fields();config.validate(running=True)
        index=u.SendMessageW(self.controls[2],0x147,0,0)
        if not 0<=index<len(self.devices):raise ValueError('Select a receiver')
        if config.sample_rate is not None and self.supported_rates is not None and config.sample_rate not in self.supported_rates:
            raise ValueError('This receiver does not support the saved MSPS rate. Choose Auto or a listed rate.')
        dev=receivers.open_receiver(self.devices[index],config)
        if not self.history.snapshot()[1]:self.history.clear()
        self.hold_control.reset()
        self.stop.clear();self.report=None;self.render_lists();self.enable(True)
        def notify(report):
            try:self.reports.get_nowait()
            except queue.Empty:pass
            self.reports.put_nowait(copy.deepcopy(report))
        def work():
            engine.run(config,dev,self.stop,notify,self.history,self.hold_control,self.detail)
        self.worker=threading.Thread(target=work)
        self.worker.start()

    def open_detail(self):
        if self.detail_window is None:
            from .detail_window import DetailWindow
            self.detail_window=DetailWindow(self)
        else:u.ShowWindow(self.detail_window.hwnd,5)

    def toggle_hold(self):
        if self.worker is None:return
        if self.hold_control.get()[0]:self.hold_control.release()
        else:
            if not self.hold_control.request():return
            self.open_detail()
        self.set_text(43,'Resume scanning' if self.hold_control.get()[0] else 'Hi-res hold')

    def tick(self):
        previous=self.report
        try:
            self.report=self.reports.get_nowait();self.render_lists()
            r=self.report;s=r['stability'];ppm='—' if r['correction'] is None else f'{r["ppm"]:+.6f} PPM'
            if self.selected_rate() is None and r.get('sample_rate') and self.auto_rate!=r['sample_rate']:
                self.auto_rate=r['sample_rate'];self.render_rates(None)
            spread='—' if s['repeatability_hz'] is None else f'{s["repeatability_hz"]:.1f}'
            self.set_text(14,ppm)
            self.error_text=r.get('error')
            stopped=r['listening']=='Stopped'
            hold=r.get('hold')
            self.set_text(17,'Receiver error' if self.error_text else 'Stopped' if stopped else hold['correction_status'] if hold and hold['correction_status']!='Live references' else '✓ SDR stable' if s['ready'] else '◷ SDR settling')
            self.tips[self.controls[17]]=self.error_text or ('Stopped.' if stopped else 'Recent repeatability is within 25 Hz; monitoring continues.' if s['ready'] else 'Measuring SDR stability; TX values are still provisional.')
            self.set_text(18,f'Spread {spread} / 25 Hz')
            self.set_text(43,'Resume scanning' if self.hold_control.get()[0] else 'Hi-res hold')
            if hold and hold['correction_status']!='Live references':
                self.tips[self.controls[17]]='Reference correction is fixed while this band is held. Drift can include the SDR clock. Resume scanning for fresh reference checks.'
            # Keep the session overview inexpensive; the detailed plot retains
            # its 10 Hz refresh and every measurement is still recorded.
            if not hold or previous is None or int(r['elapsed_seconds']*2)!=int(previous['elapsed_seconds']*2):
                u.InvalidateRect(self.controls[41],None,False)
        except queue.Empty:pass
        if self.worker is not None and not self.worker.is_alive():
            self.worker.join();self.worker=None;self.enable(False)
            if not self.closing:self.update_rates()
        if self.detail_window is not None:self.detail_window.update()
        u.EnableWindow(self.controls[43],self.worker is not None and self.hold_control.tuned_center() is not None and not self.stop.is_set())
        if self.closing and self.worker is None:u.DestroyWindow(self.hwnd)

    def layout(self):
        if not self.controls:return
        rect=W.RECT();u.GetClientRect(self.hwnd,C.byref(rect));w,h=rect.right,rect.bottom
        positions={1:(16,18,65,24),2:(84,12,w-819,230),11:(w-720,18,50,24),12:(w-665,12,105,230),
                   3:(w-550,12,85,28),4:(w-450,18,38,22),5:(w-410,12,55,28),
                   6:(w-340,18,75,22),7:(w-260,12,85,28),8:(w-160,12,65,28),9:(w-85,12,70,28),
                   19:(12,48,w-24,46),17:(24,62,175,26),14:(205,62,185,26),18:(405,62,w-545,26),15:(w-139,62,115,26)}
        y=104
        inset=12;toolbar_top=26;body_top=64;section_gap=12
        # Keep controls below the native group-box caption, with the same
        # content inset and bottom padding in the tables and chart.
        chart_min=220 if self.show_history else 0
        available=max(60,(h-y-2*(body_top+inset+section_gap)-14-chart_min)//2)
        for base in (20,30):
            count=u.SendMessageW(self.controls[base+4],0x1004,0,0)
            row_h=25;item=W.RECT();item.left=0
            if count and u.SendMessageW(self.controls[base+4],0x100E,0,C.addressof(item)):
                row_h=max(20,item.bottom-item.top)
            header=W.RECT();u.GetClientRect(u.SendMessageW(self.controls[base+4],0x101F,0,0),C.byref(header))
            table_h=min(available,max(26,header.bottom-header.top)+row_h*max(3,count)+4)
            positions.update({base:(12,y,w-24,body_top+table_h+inset),base+5:(w-490,y+toolbar_top,85,140),
                              base+1:(w-390,y+toolbar_top,150,27),base+2:(w-230,y+toolbar_top,100,27),
                              base+3:(w-120,y+toolbar_top,95,27),base+4:(24,y+body_top,w-48,table_h)})
            widths=(190,(w-398)//3,(w-398)//3,(w-398)//3,140)
            for i,width in enumerate(widths):u.SendMessageW(self.controls[base+4],0x101E,i,width)
            y+=body_top+table_h+inset+section_gap
        chart_h=max(220,h-y-14)
        positions.update({40:(12,y,w-24,chart_h),42:(w-48-95,0,95,27),
                          43:(w-48-389,0,140,27),44:(w-48-237,0,130,27),
                          41:(24,y+toolbar_top,w-48,chart_h-toolbar_top-inset)})
        for key in (40,41,42,43,44):u.ShowWindow(self.controls[key],8 if self.show_history else 0)
        for key,box in positions.items():u.MoveWindow(self.controls[key],*box,True)

    def chart_proc(self,hwnd,message,wparam,lparam):
        if message==0x111 and wparam in (42,43,44):
            self.command(wparam);return 0
        if message in (0xF,0x318):
            rect=W.RECT();u.GetClientRect(hwnd,C.byref(rect));w,h=rect.right,rect.bottom
            if w<=0 or h<=0:return 0
            end,series=self.history.snapshot()
            if message==0x318:
                chart.draw(wparam,w,h,end,series,self.config.references,self.config.carriers,self.chart_font)
            else:
                paint=PAINT();dc=u.BeginPaint(hwnd,C.byref(paint))
                memory=g.CreateCompatibleDC(dc);bitmap=g.CreateCompatibleBitmap(dc,w,h);old=g.SelectObject(memory,bitmap)
                try:
                    chart.draw(memory,w,h,end,series,self.config.references,self.config.carriers,self.chart_font)
                    g.BitBlt(dc,0,0,w,h,memory,0,0,0xCC0020)
                finally:
                    g.SelectObject(memory,old);g.DeleteObject(bitmap);g.DeleteDC(memory);u.EndPaint(hwnd,C.byref(paint))
            return 0
        if message==0x14:return 1
        return u.DefWindowProcW(hwnd,message,wparam,lparam)

    def draw_table(self,draw):
        if draw.draw.stage in (1,0x10001):return 0x20
        if draw.draw.stage==0x30002 and draw.subitem==0:
            row=int(draw.draw.item);key=int(draw.draw.header.id)
            if row<len(self.display_rows.get(key,[])):
                rect=W.RECT();rect.left=0
                if u.SendMessageW(draw.draw.header.hwnd,0x100E,row,C.addressof(rect)):
                    width=u.SendMessageW(draw.draw.header.hwnd,0x101D,0,0)
                    chart.swatch(draw.draw.dc,rect.left+width-34,(rect.top+rect.bottom)//2,row,key==24)
            return 0
        if draw.draw.stage==0x30001:
            row=int(draw.draw.item);key=int(draw.draw.header.id)
            rows=self.display_rows.get(key,[])
            if not u.SendMessageW(draw.draw.header.hwnd,0x102C,row,2)&2:
                draw.background=0xF2F2F2 if row%2 else 0xFFFFFF
                draw.text_color=TEXT
                if row<len(rows):
                    elapsed=self.report['elapsed_seconds'] if self.report else 0
                    ready=self.report['stability']['ready'] if self.report else False
                    if not rows[row].get('accepted'):draw.text_color=GRAY
                    if draw.subitem==4:draw.text_color=row_status(rows[row],key==24,elapsed,ready)[1]
            if draw.subitem==0:return 0x10 # request postpaint for the trace swatch
        return 0

    def add_tip(self,hwnd,meaning):
        self.tips[hwnd]=meaning
        tool=TOOL();tool.size=C.sizeof(tool);tool.flags=0x101;tool.hwnd=self.hwnd;tool.id=hwnd
        tool.text=C.cast(C.c_void_p(-1),W.LPWSTR)
        u.SendMessageW(self.tooltip,0x432,0,C.addressof(tool))

    def tip_text(self,hwnd):
        meaning=self.tips.get(hwnd,'')
        if not isinstance(meaning,int):return meaning
        hit=HIT();u.GetCursorPos(C.byref(hit.point));u.ScreenToClient(hwnd,C.byref(hit.point))
        index=u.SendMessageW(hwnd,0x1039,0,C.addressof(hit))
        rows=self.display_rows.get(meaning,[])
        if not 0<=index<len(rows):return ''
        row=rows[index];elapsed=self.report['elapsed_seconds'] if self.report else 0
        ready=self.report['stability']['ready'] if self.report else False
        if hit.subitem==3:return '90-second average; P25 sync bits only.'
        if hit.subitem==0:
            sampling='Sampling this frequency. ' if row['known_hz'] in (self.report or {}).get('sampling_frequency_hz',[]) else ''
            return sampling+('Dashed reference' if meaning==24 else 'Solid transmitter')+' trace; color matches the chart.'
        return row_status(row,meaning==24,elapsed,ready)[2]

    def command(self,key):
        if key in (1001,1002,1003) and self.worker is not None:return
        if key==1004:u.SendMessageW(self.hwnd,0x10,0,0)
        elif key==1005:u.MessageBoxW(self.hwnd,'Open25 SDR Calibrate 0.9.2\nNative Windows SDR calibration.','About Open25 SDR Calibrate',0x40)
        elif key==1006:
            self.show_history=not self.show_history
            u.CheckMenuItem(self.menu,1006,8 if self.show_history else 0);self.layout()
        elif key==1007:u.MessageBoxW(self.hwnd,'✓ Used / within ±100 Hz\n◇ Excluded reference\n↑ Raise TX offset   ↓ Lower TX offset\n○ SDR settling\n— No fresh reading   ▶ Sampling\n\nTable color swatches match chart lines.\nDashed: references. Solid: transmitters.\nChart: Hz error after SDR correction.\nZero: on frequency. Positive: high. Negative: low.\n\nHover over a row for details.','Symbols',0x40)
        elif key==42:self.history.clear();u.InvalidateRect(self.controls[41],None,False)
        elif key==43:self.toggle_hold()
        elif key in (44,1008):self.open_detail()
        elif key==3:self.refresh()
        elif key==8:self.start()
        elif key==9:self.stop.set();self.set_text(17,'Stopping…')
        elif key==1001:
            if not self.confirm_dirty():return
            path=self.file_dialog()
            if path:
                config=settings.load(path);self.config=config;self.path=path;self.report=None
                self.dirty=False;self.load_fields();self.render_lists()
        elif key in (1002,1003):
            path=self.file_dialog(True) if key==1003 else self.path
            if path:self.save(path)
        elif key in (22,23,32,33):self.edit_frequency('references' if key<30 else 'carriers',20 if key<30 else 30,key in (23,33))

    def window_proc(self,hwnd,message,wparam,lparam):
        try:
            if message==5:self.layout();return 0
            if message==0x4E:
                header=C.cast(lparam,C.POINTER(HEADER)).contents
                if header.code==-530 and header.hwnd==getattr(self,'tooltip',None):
                    tip=C.cast(lparam,C.POINTER(TIP)).contents
                    self.tip_buffer=C.create_unicode_buffer(self.tip_text(header.id))
                    tip.text=C.cast(self.tip_buffer,W.LPWSTR);return 0
                if header.code==-12 and header.id in (24,34):
                    return self.draw_table(C.cast(lparam,C.POINTER(LISTDRAW)).contents)
            if message==0x138:
                if u.GetDlgCtrlID(lparam)==17:
                    g.SetTextColor(wparam,ORANGE if self.error_text or 'settling' in self.text(17) else GREEN if 'stable' in self.text(17) else GRAY);g.SetBkMode(wparam,1)
                    return u.GetSysColorBrush(15)
            if message==0x24: # minimum tracking size, native resizable window
                a=C.cast(lparam,C.POINTER(C.c_long));a[6]=1060;a[7]=720;return 0
            if message==0x111:
                key=wparam&0xffff;notification=(wparam>>16)&0xffff
                if key in (5,7) and notification==0x300:
                    self.dirty=True
                    self.file_label()
                elif key==12 and notification==1:
                    self.dirty=True;self.file_label()
                    self.render_rates(self.selected_rate())
                elif key==2 and notification==1:self.update_rates()
                elif key in (25,35) and notification==1:self.render_lists()
                elif notification==0:self.command(key)
                return 0
            if message==0x113:self.tick();return 0
            if message==0x10:
                if not self.confirm_dirty():return 0
                self.closing=True;self.stop.set()
                if self.worker is None:u.DestroyWindow(hwnd)
                else:self.set_text(17,'Stopping…')
                return 0
            if message==2:
                u.KillTimer(hwnd,1)
                if hasattr(self,'font'):g.DeleteObject(self.font);g.DeleteObject(self.bold);g.DeleteObject(self.chart_font)
                if hasattr(self,'images'):common.ImageList_Destroy(self.images)
                if self.icon:u.DestroyIcon(self.icon)
                u.PostQuitMessage(0);return 0
        except Exception as e:self.error(e);return 0
        return u.DefWindowProcW(hwnd,message,wparam,lparam)

    def loop(self):
        msg=W.MSG()
        while True:
            result=u.GetMessageW(C.byref(msg),None,0,0)
            if result==-1:raise C.WinError(C.get_last_error())
            if result==0:return
            if 0x200<=msg.message<=0x20E:u.SendMessageW(self.tooltip,0x407,0,C.addressof(msg))
            if msg.message==0x100 and msg.wParam in (ord('O'),ord('S')) and u.GetKeyState(0x11)&0x8000:
                u.SendMessageW(self.hwnd,0x111,1001 if msg.wParam==ord('O') else 1003 if u.GetKeyState(0x10)&0x8000 else 1002,0)
                continue
            if self.detail_window is not None and u.IsDialogMessageW(self.detail_window.hwnd,C.byref(msg)):continue
            if not u.IsDialogMessageW(self.hwnd,C.byref(msg)):
                u.TranslateMessage(C.byref(msg));u.DispatchMessageW(C.byref(msg))

def main():
    try:
        u.SetProcessDpiAwarenessContext.argtypes=[C.c_void_p]
        u.SetProcessDpiAwarenessContext(C.c_void_p(-4))
        common.InitCommonControls()
        App().loop()
    except Exception as e:u.MessageBoxW(None,str(e),'Open25 SDR Calibrate',0x10)
