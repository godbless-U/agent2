"""Optional trusted libarchive DLL/SO adapter. Reads entry data only, never extracts paths itself."""
import ctypes as C
import os, stat
from pathlib import Path

class ExtraArchive:
    def __init__(self,lib,path):
        dll=Path(lib).expanduser().resolve()
        if not dll.is_file(): raise ValueError('Select a trusted local libarchive DLL/SO')
        self.lib=C.CDLL(str(dll)); self.a=None
        def bind(n,rest,args):
            f=getattr(self.lib,n); f.restype=rest; f.argtypes=args; return f
        P=C.c_void_p; I=C.c_int; S=C.c_char_p
        self.new=bind('archive_read_new',P,[]); self.free=bind('archive_read_free',I,[P]); self.err=bind('archive_error_string',S,[P]); self.head=bind('archive_read_next_header',I,[P,C.POINTER(P)])
        self.read=bind('archive_read_data',C.c_ssize_t,[P,P,C.c_size_t]); self.skip=bind('archive_read_data_skip',I,[P]); self.path=bind('archive_entry_pathname_utf8',S,[P]); self.fallback_path=bind('archive_entry_pathname',S,[P]); self.size=bind('archive_entry_size',C.c_int64,[P]); self.typ=bind('archive_entry_filetype',C.c_uint,[P]); self.hard=bind('archive_entry_hardlink',S,[P]); self.symlink=bind('archive_entry_symlink',S,[P]); self.encrypted=bind('archive_entry_is_encrypted',I,[P]); self.has_size=bind('archive_entry_size_is_set',I,[P]); self.a=self.new()
        try:
            if not self.a: raise RuntimeError('libarchive allocation failed')
            for n in ('archive_read_support_filter_none','archive_read_support_format_7zip','archive_read_support_format_rar','archive_read_support_format_rar5'):
                if hasattr(self.lib,n): self.check(bind(n,I,[P])(self.a))
            if os.name=='nt' and hasattr(self.lib,'archive_read_open_filename_w'):
                self.check(bind('archive_read_open_filename_w',I,[P,C.c_wchar_p,C.c_size_t])(self.a,str(path),256*1024))
            else: self.check(bind('archive_read_open_filename',I,[P,S,C.c_size_t])(self.a,os.fsencode(path),256*1024))
        except BaseException: self.close(); raise
    def check(self,n):
        if n<0: raise ValueError((self.err(self.a) or b'libarchive error').decode('utf-8','replace'))
    def entries(self):
        while True:
            e=C.c_void_p(); rc=self.head(self.a,C.byref(e))
            if rc==1: return
            self.check(rc); name=(self.path(e) or self.fallback_path(e) or b'').decode('utf-8','replace'); size=self.size(e); typ=self.typ(e)
            if typ==stat.S_IFDIR: self.check(self.skip(self.a)); continue
            if typ!=stat.S_IFREG or self.hard(e) or self.symlink(e) or self.encrypted(e) or not self.has_size(e) or size<0:
                yield name,max(size,0),None,'Non-regular, encrypted or unknown-size archive member'
            else: yield name,size,lambda:EntryStream(self),' '
            self.check(self.skip(self.a))
    def close(self):
        if self.a: self.free(self.a); self.a=None
    def __enter__(self): return self
    def __exit__(self,*_): self.close()

class EntryStream:
    def __init__(self,owner): self.owner=owner
    def read(self,n):
        n=min(n,256*1024); buf=C.create_string_buffer(n); count=self.owner.read(self.owner.a,buf,n); self.owner.check(count); return buf.raw[:count]
    def __enter__(self): return self
    def __exit__(self,*_): pass
