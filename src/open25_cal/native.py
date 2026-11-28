"""Load only the application Windows DLL bundle or an explicit test library."""
import ctypes as C
from pathlib import Path
import sys

_directory = None

def load(name, explicit=None):
    if explicit:
        return C.CDLL(explicit)
    if sys.platform != "win32":
        raise OSError("This application requires Windows")
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "native"
    import os
    global _directory
    if _directory is None:
        _directory = os.add_dll_directory(str(root))
    return C.CDLL(str(root / name))
