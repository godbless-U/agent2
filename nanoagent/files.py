"""Bounded, non-executing ingestion of local files and ZIP/TAR archives."""
import ast, codecs, hashlib, json, os, re, shutil, stat, tarfile, time, uuid, zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET
from .resources import MB

TEXT=set('txt md markdown csv tsv json jsonl xml yaml yml ini toml cfg conf log sql php phtml py js jsx ts tsx css scss sass html htm svg java kt kts c cpp h hpp cs go rs rb sh bash ps1 bat cmd r lua vue svelte dart env gitignore gitattributes dockerfile makefile properties gradle tex rst eml'.split())
OFFICE={'.docx','.xlsx','.pptx','.odt','.ods','.odp'}
ARCHIVE={'.zip','.tar','.gz','.tgz','.bz2','.xz','.tbz2','.txz'}
EXTRA_ARCHIVE={'.rar','.7z'}
RESERVED={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}

def safe_parts(name):
    name=name.replace('\\','/'); parts=name.rstrip('/').split('/')
    if not parts or len(parts)>64 or name.startswith('/') or any(not p or p in ('.','..') or len(p)>240 or p.endswith(('.', ' ')) or re.search(r'[<>:"|?*\x00-\x1f]',p) or p.split('.')[0].upper() in RESERVED for p in parts):
        raise ValueError('Unsafe path: '+name[:200])
    return parts

def safe_path(root,name):
    parts=safe_parts(name); root=Path(root).resolve(); p=root.joinpath(*parts)
    # Never follow links within a workspace, including Windows junction/reparse points.
    for i in range(1,len(parts)+1):
        q=root.joinpath(*parts[:i])
        if q.exists() or q.is_symlink():
            st=q.lstat()
            if q.is_symlink() or getattr(st,'st_file_attributes',0)&0x400: raise ValueError('Link/reparse path denied')
    if not p.resolve().is_relative_to(root): raise ValueError('Path escapes workspace')
    return p

def is_link(p):
    return p.is_symlink() or bool(getattr(p.lstat(),'st_file_attributes',0)&0x400)

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(256*1024),b''): h.update(b)
    return h.hexdigest()

def dir_size(root):
    total=0
    for path,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if not is_link(Path(path)/d)]
        for f in files:
            p=Path(path)/f
            try:
                if not is_link(p): total+=p.stat().st_size
            except FileNotFoundError: pass
    return total

class Quota:
    def __init__(self,root,c):
        self.root=root; self.left=min(c['storage_mb']*MB-dir_size(root),shutil.disk_usage(root).free-32*MB); self.file_limit=c['max_file_mb']*MB; self.max_files=c['max_files']; self.count=0
    def take(self,n):
        if n<0 or n>self.left: raise ValueError('Storage quota exhausted')
        self.left-=n
    def file(self,size):
        self.count+=1
        if self.count>self.max_files: raise ValueError('File count limit reached')
        if size>self.file_limit: raise ValueError('Per-file size limit exceeded')
        if size>self.left: raise ValueError('Storage quota exhausted')

def copy_stream(src,dst,quota,expected):
    quota.file(expected); dst.parent.mkdir(parents=True,exist_ok=True); n=0
    try:
        with dst.open('xb') as out:
            while True:
                b=src.read(256*1024)
                if not b: break
                n+=len(b)
                if n>quota.file_limit or n>expected: raise ValueError('Expanded size exceeds declared size/limit')
                quota.take(len(b)); out.write(b)
        if n!=expected: raise ValueError('Size mismatch')
    except BaseException:
        dst.unlink(missing_ok=True); raise

def record(s,ws,rel,size=0,sha='',status='skipped',note=''):
    s.run('INSERT OR REPLACE INTO files(ws,path,bytes,sha,status,note) VALUES(?,?,?,?,?,?)',(ws,rel,size,sha,status,note[:1000]))

def zip_entries(z):
    for i in z.infolist():
        if i.is_dir(): continue
        mode=(i.external_attr>>16)&0xffff
        if stat.S_ISLNK(mode) or i.flag_bits&1: yield i.filename,i.file_size,None,'Link or encrypted entry'; continue
        if i.file_size>MB and i.file_size>max(1,i.compress_size)*200: yield i.filename,i.file_size,None,'Suspicious compression ratio'; continue
        yield i.filename,i.file_size,lambda i=i:z.open(i),' '

def tar_entries(z):
    for i in z:
        if i.isdir(): continue
        if not i.isfile(): yield i.name,i.size,None,'Non-regular entry'; continue
        yield i.name,i.size,lambda i=i:z.extractfile(i),' '

def extract_text(p,c):
    """Yield (locator, text). Read only, no macros, no execution."""
    ext=p.suffix.lower(); limit=c['max_text_chars']
    if p.name.lower().split('.')[-1] in TEXT or p.name.lower() in TEXT:
        with p.open('rb') as f:
            head=f.read(4096); f.seek(0)
            if b'\x00' in head and not head.startswith((codecs.BOM_UTF16_LE,codecs.BOM_UTF16_BE)): raise ValueError('Binary data in text file')
            enc='utf-16' if head.startswith((codecs.BOM_UTF16_LE,codecs.BOM_UTF16_BE)) else 'utf-8-sig'
            with open(p,encoding=enc,errors='replace') as t:
                offset=0
                while True:
                    part=t.read(16000)
                    if not part: break
                    yield f'char {offset}',part; offset+=len(part)
        return
    if ext in OFFICE:
        with zipfile.ZipFile(p) as z:
            names=sorted(z.namelist()); wanted=[]
            if ext=='.docx': wanted=[n for n in names if n.startswith('word/') and re.search(r'/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$',n)]
            elif ext=='.xlsx': wanted=[n for n in names if n=='xl/sharedStrings.xml' or re.match(r'xl/worksheets/sheet\d+\.xml$',n)]
            elif ext=='.pptx': wanted=[n for n in names if re.match(r'ppt/(slides/slide|notesSlides/notesSlide)\d+\.xml$',n)]
            else: wanted=['content.xml'] if 'content.xml' in names else []
            if not wanted: raise ValueError('No supported document XML found')
            shared=[]
            for n in wanted:
                i=z.getinfo(n)
                if i.file_size>min(c['max_file_mb']*MB,16*MB): raise ValueError('Office XML exceeds limit: '+n)
                raw=z.read(i)
                if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper(): raise ValueError('DTD/entity forbidden')
                tree=ET.fromstring(raw); local=lambda e:e.tag.rsplit('}',1)[-1]
                if ext=='.xlsx' and n.endswith('sharedStrings.xml'):
                    shared=[''.join(t.text or '' for t in e.iter() if local(t)=='t') for e in tree if local(e)=='si']; continue
                if ext=='.xlsx':
                    for row in (e for e in tree.iter() if local(e)=='row'):
                        vals=[]
                        for cell in row:
                            if local(cell)!='c': continue
                            val=''.join(e.text or '' for e in cell if local(e)=='v')
                            if cell.get('t')=='s' and val.isdigit() and int(val)<len(shared): val=shared[int(val)]
                            if cell.get('t')=='inlineStr': val=''.join(e.text or '' for e in cell.iter() if local(e)=='t')
                            form=''.join(e.text or '' for e in cell if local(e)=='f')
                            vals.append(f"{cell.get('r','?')}={val}"+(f' [formula={form}]' if form else ''))
                        yield n+':row '+row.get('r','?'),' | '.join(vals)+'\n'
                else:
                    for e in tree.iter():
                        if local(e) in ('p','h'):
                            text=''.join((t.text or '') for t in e.iter() if local(t) in ('t','span')) if ext in ('.docx','.pptx') else ''.join(e.itertext())
                            if text: yield n,text+'\n'
        return
    if ext=='.pdf':
        try: from pypdf import PdfReader
        except ImportError: raise ValueError('Optional pypdf is not installed')
        r=PdfReader(p)
        if r.is_encrypted: raise ValueError('Encrypted PDF')
        if len(r.pages)>2000: raise ValueError('PDF page limit')
        for i,page in enumerate(r.pages): yield f'page {i+1}',page.extract_text() or ''
        return
    if ext in ('.png','.jpg','.jpeg','.tif','.tiff','.bmp','.webp') and c.get('ocr'):
        import subprocess
        exe=Path(c['ocr']).expanduser().resolve()
        if not exe.is_file(): raise ValueError('OCR executable not found')
        r=subprocess.run([str(exe),str(p),'stdout','-l','fas+eng'],capture_output=True,timeout=min(90,c['timeout']),check=True)
        yield 'OCR',r.stdout.decode('utf-8','replace'); return
    raise NotImplementedError('No installed extractor for '+(ext or 'unknown type'))

def index_file(s,ws,p,rel,c,quota):
    size=p.stat().st_size; sha=digest(p); count=0; partial=False; pending=[]; pending_n=0; locator=''
    try:
        # Reuse exact hash only from complete indexed sources; preserve the new provenance.
        old=s.db.execute("SELECT ws,path FROM files WHERE sha=? AND status='indexed' AND ws<>? LIMIT 1",(sha,ws)).fetchone()
        ref=ws+'/'+rel
        if old:
            prefix=old['ws']+'/'+old['path']+'#'
            for row in s.db.execute('SELECT ref,body FROM chunks WHERE scope=? AND kind=\'file\' AND substr(ref,1,?)=?',(old['ws'],len(prefix),prefix)):
                quota.take(len(row['body'].encode('utf-8'))*4+256); s.add_chunk('file',ref+'#'+row['ref'][len(prefix):],ws,row['body']); count+=len(row['body'])
            record(s,ws,rel,size,sha,'indexed','Reused SHA-256 index'); return
        def flush():
            nonlocal pending_n
            if pending:
                body=''.join(pending); quota.take(len(body.encode('utf-8'))*4+256); s.add_chunk('file',ref+'#'+locator,ws,body); pending.clear(); pending_n=0
        for loc,txt in extract_text(p,c):
            if not txt: continue
            remaining=c['max_text_chars']-count
            if len(txt)>remaining: txt=txt[:max(0,remaining)]; partial=True
            if not pending: locator=loc
            if txt: pending.append(txt); pending_n+=len(txt); count+=len(txt)
            if pending_n>=4000 or partial: flush()
            if partial: break
        flush()
        status='partial' if partial else 'indexed' if count else 'metadata-only'
        note=f'{count} extracted characters'+ ('; text cap reached' if partial else '; no extractable text' if not count else '')
    except NotImplementedError as e: status='metadata-only'; note=str(e)
    except Exception as e: status='partial' if count else 'error'; note=type(e).__name__+': '+str(e)
    record(s,ws,rel,size,sha,status,note)

def ingest(s,source,c):
    src=Path(source).expanduser()
    if not src.exists() or is_link(src): raise ValueError('Source missing or symlink/reparse point')
    if src.is_dir() and s.root.resolve().is_relative_to(src.resolve()): raise ValueError('Cannot import a parent of the application data directory (recursive copy)')
    ws=uuid.uuid4().hex[:12]; root=s.root/'workspaces'/ws; root.mkdir(); quota=Quota(s.root,c)
    s.run('INSERT INTO workspaces VALUES(?,?,?,?)',(ws,src.name,time.time(),'importing'))
    def archive(p,base,depth):
        if depth>c['max_depth']: record(s,ws,base,0,'','partial','Nested archive depth limit'); return
        seen=set()
        try:
            use_zip=zipfile.is_zipfile(p)
            extra=p.suffix.lower() in EXTRA_ARCHIVE and not use_zip
            if extra:
                from .archive_extra import ExtraArchive
                reader=ExtraArchive(c['archive_lib'],p)
            else: reader=zipfile.ZipFile(p) if use_zip else tarfile.open(p,'r:*')
            with reader as z:
                for name,size,op,note in (z.entries() if extra else zip_entries(z) if use_zip else tar_entries(z)):
                    rel=base+'/'+name.replace('\\','/')
                    if quota.count>=quota.max_files:
                        record(s,ws,base+'/[limit]',0,'','partial','File count limit; remaining entries not scanned'); break
                    try:
                        safe_parts(name)
                        dst=safe_path(root,rel); key=rel.casefold()
                        if key in seen or dst.exists(): raise ValueError('Duplicate or conflicting entry')
                        seen.add(key)
                        if op is None: raise ValueError(note)
                        with op() as f: copy_stream(f,dst,quota,size)
                        visit(dst,rel,depth)
                    except Exception as e:
                        # Keep a unique record for duplicates rather than overwriting a valid entry.
                        bad=rel if not s.db.execute('SELECT 1 FROM files WHERE ws=? AND path=?',(ws,rel)).fetchone() else rel+' [rejected '+uuid.uuid4().hex[:6]+']'
                        record(s,ws,bad,size,'','skipped',str(e)); quota.count+=1
        except Exception as e: record(s,ws,base+'/[archive-error]',0,'','error',str(e))
    def visit(p,rel,depth):
        if p.suffix.lower() in ARCHIVE or (p.suffix.lower() in EXTRA_ARCHIVE and c.get('archive_lib')):
            record(s,ws,rel,p.stat().st_size,digest(p),'archive','See nested entries and coverage ledger')
            archive(p,rel+'.contents',depth+1)
        else: index_file(s,ws,p,rel,c,quota)
    try:
        if src.is_file():
            name=src.name; dst=safe_path(root,name)
            with src.open('rb') as f: copy_stream(f,dst,quota,src.stat().st_size)
            visit(dst,name,0)
        elif src.is_dir():
            for path,dirs,files in os.walk(src,followlinks=False):
                if quota.count>=quota.max_files: record(s,ws,'[limit]',0,'','partial','File count cap; remaining directory not scanned'); break
                for d in dirs[:]:
                    q=Path(path)/d
                    if is_link(q): dirs.remove(d); record(s,ws,q.relative_to(src).as_posix(),0,'','skipped','Directory link')
                for name in files:
                    if quota.count>=quota.max_files: record(s,ws,'[limit]',0,'','partial','File count cap; remaining directory not scanned'); break
                    p=Path(path)/name; rel=p.relative_to(src).as_posix()
                    try:
                        if is_link(p) or not p.is_file(): raise ValueError('Non-regular file or link')
                        dst=safe_path(root,rel)
                        with p.open('rb') as f: copy_stream(f,dst,quota,p.stat().st_size)
                        visit(dst,rel,0)
                    except Exception as e: record(s,ws,rel,0,'','skipped',str(e)); quota.count+=1
        else: raise ValueError('Unsupported source')
    except Exception as e: record(s,ws,'[import-error]',0,'','error',str(e))
    s.run('UPDATE workspaces SET status=? WHERE id=?',('finished-with-limits' if s.db.execute("SELECT 1 FROM files WHERE ws=? AND status IN ('partial','error','skipped','metadata-only') LIMIT 1",(ws,)).fetchone() else 'finished',ws)); s.event('import',ws)
    return ws,inventory(s,ws)

def require_ws(s,ws):
    if not ws or not s.db.execute('SELECT 1 FROM workspaces WHERE id=?',(ws,)).fetchone(): raise ValueError('Select an imported workspace first.')
    return s.root/'workspaces'/ws

def inventory(s,ws):
    require_ws(s,ws)
    rows=s.rows('SELECT status,count(*) AS count,sum(bytes) AS bytes FROM files WHERE ws=? GROUP BY status',(ws,))
    issues=s.rows("SELECT path,status,note FROM files WHERE ws=? AND status NOT IN ('indexed','archive') ORDER BY path LIMIT 30",(ws,))
    return {'workspace':ws,'counts':rows,'issues_first_30':issues,'note':'Inventory is not a proof of semantic understanding. Limits and unsupported formats are reported.'}

def duplicates(s,ws):
    require_ws(s,ws); groups=s.rows("SELECT sha,count(*) AS count,max(bytes) AS bytes FROM files WHERE ws=? AND sha<>'' GROUP BY sha HAVING count(*)>1 ORDER BY count DESC LIMIT 100",(ws,))
    for g in groups: g['paths']=s.rows('SELECT path FROM files WHERE ws=? AND sha=? LIMIT 100',(ws,g['sha']))
    return groups

def audit(s,ws):
    root=require_ws(s,ws); results=[]; checked=0; not_checked=0
    for r in s.db.execute('SELECT path,status FROM files WHERE ws=?',(ws,)):
        p=Path(r['path']); ext=p.suffix.lower()
        if ext not in ('.py','.json'): continue
        if r['status'] not in ('indexed','partial'): not_checked+=1; continue
        try:
            target=safe_path(root,r['path'])
            if target.stat().st_size>2*MB: not_checked+=1; continue
            text=target.read_text(encoding='utf-8-sig'); checked+=1
            if ext=='.py': ast.parse(text,filename=r['path'])
            else: json.loads(text)
        except Exception as e: results.append({'path':r['path'],'error':str(e)[:500]})
    return {'checked_python_json':checked,'not_checked_candidates':not_checked,'errors':results[:100],'error_count':len(results),'scope':'Static syntax only; no code executed. No unit, integration, or security proof.'}

def write_output(s,c,name,producer):
    quota=Quota(s.root,c); safe_parts(name); out=s.root/'outputs'/(uuid.uuid4().hex[:8]+'-'+name)
    try:
        producer(out)
        if out.stat().st_size>quota.left: raise ValueError('Output exceeds quota')
        return str(out)
    except BaseException: out.unlink(missing_ok=True); raise

def export_report(s,ws,c):
    require_ws(s,ws)
    def make(p):
        # Stream complete coverage ledger to JSONL.
        with p.open('x',encoding='utf-8') as f:
            f.write(json.dumps(inventory(s,ws),ensure_ascii=False)+'\n')
            for row in s.db.execute('SELECT path,bytes,sha,status,note FROM files WHERE ws=? ORDER BY path',(ws,)):
                f.write(json.dumps(dict(row),ensure_ascii=False)+'\n')
    return write_output(s,c,'coverage.jsonl',make)
