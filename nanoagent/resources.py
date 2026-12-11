"""Resource discovery and worker controls. No network calls."""
import ctypes, json, os, platform, shutil, subprocess, sys, time
from pathlib import Path

MB = 1024 * 1024
DEFAULTS = dict(cpu_percent=10, ram_mb=1024, threads=1, storage_mb=4096,
                timeout=180, adaptive=True, battery_saver=True, model='', llama='',
                context=2048, tokens=384, ocr='', archive_lib='', online_discovery=False,
                max_files=20000, max_file_mb=64, max_text_chars=1000000,
                max_depth=3)

def hardware(path):
    d = dict(os=platform.platform(), cpu=platform.processor() or platform.machine(),
             logical_cores=os.cpu_count() or 1, total_mb=0, available_mb=0,
             free_disk_mb=shutil.disk_usage(path).free//MB, battery=None, plugged=None,
             cpu_load=None)
    try:
        import psutil
        v=psutil.virtual_memory(); d.update(total_mb=v.total//MB, available_mb=v.available//MB,
                                            physical_cores=psutil.cpu_count(logical=False),
                                            cpu_load=psutil.cpu_percent(interval=0.1))
        b=psutil.sensors_battery()
        if b: d.update(battery=b.percent,plugged=b.power_plugged)
    except (ImportError, OSError, AttributeError):
        if os.name=='nt':
            class MEM(ctypes.Structure):
                _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(x,ctypes.c_ulonglong) for x in ('total','avail','page','availpage','virt','availvirt','ext')]
            m=MEM(); m.length=ctypes.sizeof(m)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                d.update(total_mb=m.total//MB,available_mb=m.avail//MB,cpu_load=None)
        elif Path('/proc/meminfo').exists():
            m={x.split(':')[0]:int(x.split()[1]) for x in Path('/proc/meminfo').read_text().splitlines() if ':' in x and len(x.split())>1 and x.split()[1].isdigit()}
            d.update(total_mb=m.get('MemTotal',0)//1024,available_mb=m.get('MemAvailable',0)//1024)
    return d

def recommended(h):
    total=h['total_mb'] or 4096; avail=h['available_mb'] or total//2
    return dict(cpu_percent=10,ram_mb=max(128,min(2048,total//5,avail//2)),threads=max(1,min(2,h['logical_cores'])),storage_mb=max(128,min(8192,h['free_disk_mb']//10)))

def validate(c):
    out=DEFAULTS.copy(); out.update({k:v for k,v in c.items() if k in out})
    for k,lo,hi in [('cpu_percent',1,100),('ram_mb',128,65536),('threads',1,64),('storage_mb',128,1048576),('timeout',10,3600),('context',512,8192),('tokens',32,2048),('max_files',1,100000),('max_file_mb',1,16384),('max_text_chars',1000,2000000),('max_depth',0,5)]:
        out[k]=int(out[k]);
        if not lo<=out[k]<=hi: raise ValueError(f'{k}: {lo}..{hi}')
    for k in ('adaptive','battery_saver','online_discovery'):
        if not isinstance(out[k],bool): raise ValueError(k)
    for k in ('model','llama','ocr','archive_lib'):
        if not isinstance(out[k],str): raise ValueError(k)
    return out

def effective(c,h):
    c=validate(c); c['threads']=min(c['threads'],h['logical_cores'])
    if c['adaptive'] and h['available_mb']:
        # Preserve memory for OS and foreground apps; never silently increase cap.
        c['ram_mb']=min(c['ram_mb'],max(0,h['available_mb']-256))
        if h.get('cpu_load') is not None and h['cpu_load']>75: c['cpu_percent']=min(c['cpu_percent'],5); c['threads']=1
    if c['battery_saver'] and h.get('plugged') is False:
        c['cpu_percent']=min(c['cpu_percent'],5); c['threads']=1
        if (h.get('battery') or 0)<20: c['model']=''; c['ocr']=''
    return c

class WindowsJob:
    """Job contains worker and normal descendants. Not a security sandbox."""
    def __init__(self,pid,c):
        from ctypes import wintypes as w
        k=ctypes.WinDLL('kernel32',use_last_error=True); self.k=k; self.handle=None
        SIZE=ctypes.c_size_t
        class BASIC(ctypes.Structure):
            _fields_=[('perprocess',ctypes.c_longlong),('perjob',ctypes.c_longlong),('flags',w.DWORD),('minws',SIZE),('maxws',SIZE),('active',w.DWORD),('affinity',SIZE),('priority',w.DWORD),('sched',w.DWORD)]
        class IO(ctypes.Structure): _fields_=[(x,ctypes.c_ulonglong) for x in ('r','w','o','rb','wb','ob')]
        class EXT(ctypes.Structure): _fields_=[('basic',BASIC),('io',IO),('processmem',SIZE),('jobmem',SIZE),('peakprocess',SIZE),('peakjob',SIZE)]
        class CPU(ctypes.Structure): _fields_=[('flags',w.DWORD),('rate',w.DWORD)]
        k.CreateJobObjectW.argtypes=[ctypes.c_void_p,w.LPCWSTR]; k.CreateJobObjectW.restype=w.HANDLE
        k.SetInformationJobObject.argtypes=[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD]; k.SetInformationJobObject.restype=w.BOOL
        k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD]; k.OpenProcess.restype=w.HANDLE
        k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]; k.AssignProcessToJobObject.restype=w.BOOL
        k.CloseHandle.argtypes=[w.HANDLE]; k.CloseHandle.restype=w.BOOL
        self.handle=k.CreateJobObjectW(None,None)
        try:
            if not self.handle: raise ctypes.WinError(ctypes.get_last_error())
            ext=EXT(); ext.basic.flags=0x2000|0x200|0x8; ext.jobmem=c['ram_mb']*MB; ext.basic.active=8
            cpu=CPU(0x1|0x4,c['cpu_percent']*100)
            if not k.SetInformationJobObject(self.handle,9,ctypes.byref(ext),ctypes.sizeof(ext)): raise ctypes.WinError(ctypes.get_last_error())
            if not k.SetInformationJobObject(self.handle,15,ctypes.byref(cpu),ctypes.sizeof(cpu)): raise ctypes.WinError(ctypes.get_last_error())
            p=k.OpenProcess(0x0100|0x0001,False,pid)
            if not p: raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not k.AssignProcessToJobObject(self.handle,p): raise ctypes.WinError(ctypes.get_last_error())
            finally: k.CloseHandle(p)
        except BaseException: self.close(); raise
    def close(self):
        if self.handle: self.k.CloseHandle(self.handle); self.handle=None

def worker_limits(c):
    if os.name!='nt':
        import resource
        lim=c['ram_mb']*MB
        old=resource.getrlimit(resource.RLIMIT_AS)[1]
        if old!=resource.RLIM_INFINITY: lim=min(lim,old)
        resource.setrlimit(resource.RLIMIT_AS,(lim,lim))
        try: os.nice(10)
        except OSError: pass

def launch_worker(root,request,config,cancel=None):
    import threading, signal
    c=effective(config,hardware(root))
    if c['ram_mb']<128: raise RuntimeError('Available memory below minimum 128 MiB; close other apps.')
    cmd=([sys.executable,'--worker'] if getattr(sys,'frozen',False) else [sys.executable,'-m','nanoagent','--worker'])
    kw={'creationflags':subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name=='nt' else {'start_new_session':True}
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**kw)
    job=None; done=threading.Event(); result={}
    def terminate():
        if job: job.close()
        elif os.name!='nt':
            try: os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError: pass
        else: p.kill()
    try:
        if os.name=='nt': job=WindowsJob(p.pid,c)
        data=json.dumps(dict(root=str(root),request=request,config=c),ensure_ascii=False).encode('utf-8')
        def communicate():
            try: result['out'],result['err']=p.communicate(data)
            except BaseException as e: result['error']=e
            finally: done.set()
        t=threading.Thread(target=communicate,daemon=True); start=time.monotonic(); peak=0; samples=0; cpu_seen={}
        try:
            import psutil
            process=psutil.Process(p.pid)
        except (ImportError,OSError): process=None
        def sample():
            nonlocal peak,samples
            if process is None: return
            try:
                ps=[process]+process.children(recursive=True); rss=0
                for item in ps:
                    try:
                        rss+=item.memory_info().rss; ct=item.cpu_times(); cpu_seen[item.pid]=ct.user+ct.system
                    except psutil.Error: pass
                peak=max(peak,rss); samples+=1
            except psutil.Error: pass
        sample(); t.start()
        while not done.wait(.2):
            sample()
            if (cancel and cancel.is_set()) or time.monotonic()-start>c['timeout']:
                terminate(); done.wait(3); raise RuntimeError('Task cancelled or exceeded time budget.')
        if 'error' in result: raise result['error']
        if p.returncode: raise RuntimeError('Worker stopped (budget, error, or cancellation). '+result.get('err',b'')[-1500:].decode('utf-8','replace'))
        response=json.loads(result['out'].decode('utf-8'))
        elapsed=time.monotonic()-start
        response['telemetry']={'seconds':round(elapsed,3),'sampled_peak_rss_mib':round(peak/MB,2) if samples else None,'samples':samples,'observed_cpu_seconds_lower_bound':round(sum(cpu_seen.values()),3) if samples else None,'effective_cpu_cap_percent':c['cpu_percent'],'effective_commit_or_as_budget_mib':c['ram_mb'],'cap_mode':'Windows Job Object (aggregate commit)' if os.name=='nt' else 'Per-process address-space; CPU priority only','note':'Sampled RSS may miss short-lived processes; excludes GUI and external apps.'}
        return response
    finally:
        if p.poll() is None: terminate()
        if job: job.close()
        try: p.wait(timeout=2)
        except subprocess.TimeoutExpired: p.kill()
