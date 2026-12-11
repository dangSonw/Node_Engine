"""Sample one Windows runtime process and its busiest WDDM GPU engine."""
import ctypes as c
from ctypes import wintypes as w
import os
import time


class _Memory(c.Structure):
    _fields_=[('cb',w.DWORD),('faults',w.DWORD),('peak',c.c_size_t),('working_set',c.c_size_t),
              ('remaining',c.c_size_t*6)]


class _Value(c.Structure):
    _fields_=[('status',w.DWORD),('value',c.c_double)]


class _Item(c.Structure):
    _fields_=[('name',w.LPWSTR),('sample',_Value)]


class ProcessMetrics:
    def __init__(self,pid):
        self.pid=pid
        self.previous=None
        self.process=None
        self.query=w.HANDLE()
        self.counter=w.HANDLE()
        if os.name!='nt': return
        kernel=c.windll.kernel32
        kernel.OpenProcess.restype=w.HANDLE
        self.process=w.HANDLE(kernel.OpenProcess(0x1000|0x0010,False,pid))
        pdh=c.windll.pdh
        if pdh.PdhOpenQueryW(None,0,c.byref(self.query))==0:
            if pdh.PdhAddEnglishCounterW(self.query,r'\GPU Engine(*)\Utilization Percentage',0,c.byref(self.counter))==0:
                pdh.PdhCollectQueryData(self.query)

    def gpu_engine(self):
        pdh=c.windll.pdh
        if not self.counter or pdh.PdhCollectQueryData(self.query)!=0: return None
        size,count=w.DWORD(),w.DWORD()
        fmt=0x200 # PDH_FMT_DOUBLE
        pdh.PdhGetFormattedCounterArrayW(self.counter,fmt,c.byref(size),c.byref(count),None)
        if not size.value: return None
        buffer=c.create_string_buffer(size.value)
        if pdh.PdhGetFormattedCounterArrayW(self.counter,fmt,c.byref(size),c.byref(count),buffer)!=0: return None
        prefix=f'pid_{self.pid}_'
        engines={}
        for item in c.cast(buffer,c.POINTER(_Item))[:count.value]:
            if item.sample.status in (0,1) and item.name and item.name.startswith(prefix):
                key=item.name[len(prefix):]
                engines[key]=engines.get(key,0.)+item.sample.value
        valid = any(item.sample.status in (0, 1) for item in c.cast(buffer,c.POINTER(_Item))[:count.value])
        return max(engines.values(),default=0.0 if valid else None)

    def sample(self):
        cpu=memory=gpu=None
        if self.process:
            times=(w.FILETIME*4)()
            if c.windll.kernel32.GetProcessTimes(self.process,*(c.byref(t) for t in times)):
                ticks=sum((t.dwHighDateTime<<32)+t.dwLowDateTime for t in times[2:])
                now=time.perf_counter()
                if self.previous and now>self.previous[0]:
                    cpu=(ticks-self.previous[1])*1e-5/(now-self.previous[0])/(os.cpu_count() or 1)
                self.previous=now,ticks
            mem=_Memory(); mem.cb=c.sizeof(mem)
            if c.windll.psapi.GetProcessMemoryInfo(self.process,c.byref(mem),mem.cb):
                memory=mem.working_set/2**20
            gpu=self.gpu_engine()
        return dict(cpu=cpu,ram=memory,gpu=gpu)

    def close(self):
        if self.query:
            c.windll.pdh.PdhCloseQuery(self.query)
            self.query=w.HANDLE(); self.counter=w.HANDLE()
        if self.process:
            c.windll.kernel32.CloseHandle(self.process)
            self.process=None
