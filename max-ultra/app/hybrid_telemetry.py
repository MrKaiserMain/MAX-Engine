"""Lightweight optional host measurements. Logical process I/O is NOT SSD throughput."""
import ctypes
import os
from pathlib import Path

def cpu_ticks():
    try:
        if os.name == 'nt':
            idle,kernel,user=(ctypes.c_ulonglong() for _ in range(3))
            if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kernel),ctypes.byref(user)):return None
            return idle.value,kernel.value+user.value
        values=list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
        return values[3]+values[4],sum(values)
    except (OSError,ValueError,IndexError,AttributeError):return None

def cpu_percent(previous,current):
    if previous is None or current is None:return None
    idle,total=current[0]-previous[0],current[1]-previous[1]
    if total<=0 or not 0<=idle<=total:return None
    return round(100*(total-idle)/total,2)

def process_read_bytes(pid):
    """Return the engine launcher/root process counter only, not its children."""
    try:
        if os.name=='nt':
            from ctypes import wintypes
            class Counters(ctypes.Structure):
                _fields_=[(k,ctypes.c_ulonglong) for k in ('ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount')]
            k=ctypes.windll.kernel32
            k.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];k.OpenProcess.restype=wintypes.HANDLE
            k.GetProcessIoCounters.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters)];k.GetProcessIoCounters.restype=wintypes.BOOL
            k.CloseHandle.argtypes=[wintypes.HANDLE];k.CloseHandle.restype=wintypes.BOOL
            handle=k.OpenProcess(0x1000,False,pid)
            if not handle:return None
            try:
                c=Counters();return c.ReadTransferCount if k.GetProcessIoCounters(handle,ctypes.byref(c)) else None
            finally:k.CloseHandle(handle)
        values=dict(line.split(':',1) for line in Path(f'/proc/{pid}/io').read_text().splitlines())
        return int(values['rchar'])
    except (OSError,ValueError,KeyError,AttributeError):return None
