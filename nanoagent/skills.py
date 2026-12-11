"""Declarative, versioned skills and plugins; never execute imported code."""
import ast,csv,json,re,time,uuid,zipfile,hashlib
from pathlib import Path
from .files import inventory,duplicates,audit,export_report,require_ws,safe_path,safe_parts,write_output,Quota,MB,digest

CATALOG=[
 {'id':'project-audit','name':'ممیزی ساختاری پروژه','description':'Inventory, duplicate detection, Python and JSON static syntax, coverage report. ممیزی فایل پروژه زیپ کد','steps':[{'tool':'inventory'},{'tool':'audit'},{'tool':'duplicates'},{'tool':'export_report'}]},
 {'id':'duplicate-finder','name':'یافتن فایل تکراری','description':'Duplicate files via SHA256. تکراری هش فایل','steps':[{'tool':'duplicates'}]},
 {'id':'coverage-report','name':'گزارش پوشش فایل‌ها','description':'Full local file coverage ledger. گزارش فایل پوشش','steps':[{'tool':'inventory'},{'tool':'export_report'}]},
 {'id':'csv-cleaner','name':'پاکسازی CSV','description':'Exact duplicate row removal into new output. اکسل سی اس وی پاکسازی','steps':[{'tool':'csv_dedup','path':'${path}'}]},
 {'id':'knowledge-search','name':'جستجوی دانش','description':'Search project and global evidence. حافظه دانش جستجو','steps':[{'tool':'search','query':'${query}'}]},
 {'id':'syntax-check','name':'تست ساختار کد','description':'Static Python/JSON syntax tests. تست سینتکس','steps':[{'tool':'audit'}]}
]
RULES={'inventory':{},'duplicates':{},'audit':{},'export_report':{},'search':{'query':str},'calc':{'expression':str},'csv_dedup':{'path':str},'replace_text':{'path':str,'old':str,'new':str,'count':int}}

def validate_steps(steps):
    if not isinstance(steps,list) or not 1<=len(steps)<=12: raise ValueError('Require 1..12 steps')
    for step in steps:
        if not isinstance(step,dict) or step.get('tool') not in RULES: raise ValueError('Unknown tool; executable code is not allowed')
        rule=RULES[step['tool']]
        if set(step)!=set(rule)|{'tool'}: raise ValueError('Invalid tool arguments')
        for k,typ in rule.items():
            v=step[k]
            if type(v)!=typ or (typ is str and (len(v)>12000 or not v and k!='new')): raise ValueError('Invalid argument '+k)
            if k=='count' and not 1<=v<=100: raise ValueError('Replacement count must be 1..100')
            if k=='path' and '${' not in v: safe_parts(v)
    return steps

def validate_manifest(m):
    if not isinstance(m,dict): raise ValueError('Manifest must be object')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}',m.get('id','')): raise ValueError('Invalid skill ID')
    for k in ('name','description'):
        if not isinstance(m.get(k),str) or not 1<=len(m[k])<=1200: raise ValueError('Invalid '+k)
    ver=m.get('version','1.0.0')
    if not isinstance(ver,str) or not re.fullmatch(r'\d+\.\d+\.\d+',ver): raise ValueError('Expected numeric version')
    return {'id':m['id'],'name':m['name'],'description':m['description'],'version':ver,'kind':m.get('kind') if m.get('kind') in ('plugin','skill') else 'skill','steps':validate_steps(m.get('steps'))}

def install(s,m,activate=False):
    m=validate_manifest(m); key=m['id']+'@'+m['version']; payload=json.dumps(m,ensure_ascii=False)
    old=s.db.execute('SELECT manifest FROM skills WHERE id=?',(key,)).fetchone()
    if old and old['manifest']!=payload: raise ValueError('Version already exists with different content. Increment version.')
    # Catalog entries are shipped, declarative, and validated. Custom/imported are draft until explicit approval.
    s.run('INSERT OR IGNORE INTO skills VALUES(?,?,?,?)',(key,payload,'active' if activate else 'draft',time.time()))
    s.event('skill-installed',key); return key

def activate(s,key):
    row=s.db.execute('SELECT manifest FROM skills WHERE id=?',(key,)).fetchone()
    if not row: raise ValueError('Unknown skill')
    m=validate_manifest(json.loads(row['manifest'])); s.run("UPDATE skills SET status='active' WHERE id=?",(key,)); s.event('skill-activated',key)
    return {'id':key,'status':'active','validation':'Schema and allowed tools only; task-specific execution still requires testing.'}

def import_package(s,path,c):
    p=Path(path); m=None
    if p.is_dir(): p=p/'nanoagent.json'
    if p.stat().st_size>min(c['max_file_mb']*MB,16*MB): raise ValueError('Package too large')
    if p.suffix.lower()=='.zip':
        with zipfile.ZipFile(p) as z:
            found=[x for x in z.infolist() if x.filename.replace('\\','/').split('/')[-1]=='nanoagent.json']
            if len(found)!=1: raise ValueError('Require exactly one nanoagent.json; no scripts imported.')
            i=found[0]; safe_parts(i.filename)
            if i.file_size>128*1024: raise ValueError('Manifest too large')
            m=json.loads(z.read(i))
    elif p.name=='SKILL.md':
        # Instruction-only imported skills are indexed as untrusted reference, never executable.
        text=p.read_text(encoding='utf-8')
        if len(text)>40000: raise ValueError('SKILL.md too long')
        s.add_chunk('skill-reference',str(p),'global',text); return {'status':'reference-only','note':'SKILL.md indexed as untrusted reference; scripts not installed.'}
    else:
        if p.stat().st_size>128*1024: raise ValueError('Manifest too large')
        m=json.loads(p.read_text(encoding='utf-8'))
    return {'id':install(s,m),'status':'draft','note':'Review and activate explicitly. Executable content ignored.'}

def export_skill(s,key,c):
    row=s.db.execute('SELECT manifest FROM skills WHERE id=?',(key,)).fetchone()
    if not row: raise ValueError('Unknown skill')
    m=validate_manifest(json.loads(row['manifest']))
    def create(p):
        with zipfile.ZipFile(p,'x',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr(m['id']+'/nanoagent.json',json.dumps(m,ensure_ascii=False,indent=2))
            # JSON-quoted description is valid YAML scalar; use single-line metadata.
            z.writestr(m['id']+'/SKILL.md','---\nname: '+m['id']+'\ndescription: '+json.dumps(m['description'],ensure_ascii=False)+'\n---\n\n# '+m['name']+'\n\nRun the validated declarative workflow in nanoagent.json. Review permissions and verify outputs.\n')
    return write_output(s,c,m['id']+'.zip',create)

def calc(expr):
    import operator,math
    tree=ast.parse(expr,mode='eval'); ops={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod,ast.Pow:operator.pow}
    if sum(1 for _ in ast.walk(tree))>80: raise ValueError('Expression too complex')
    def ev(n):
        if isinstance(n,ast.Constant) and type(n.value) in (float,int): x=n.value
        elif isinstance(n,ast.UnaryOp) and type(n.op) in (ast.UAdd,ast.USub): x=ev(n.operand)*(-1 if isinstance(n.op,ast.USub) else 1)
        elif isinstance(n,ast.BinOp) and type(n.op) in ops:
            a,b=ev(n.left),ev(n.right)
            if isinstance(n.op,ast.Pow) and abs(b)>12: raise ValueError('Exponent limit')
            x=ops[type(n.op)](a,b)
        else: raise ValueError('Only arithmetic expressions allowed')
        if type(x) not in (int,float) or abs(x)>1e50 or not math.isfinite(x): raise ValueError('Numeric range exceeded')
        return x
    return ev(tree.body)

def substitute(steps,params):
    if not isinstance(params,dict): raise ValueError('Parameters must be a JSON object')
    result=[]
    for step in steps:
        v={}
        for k,x in step.items():
            if isinstance(x,str) and re.fullmatch(r'\$\{[a-z_]+\}',x):
                if x[2:-1] not in params: raise ValueError('Missing parameter '+x)
                x=params[x[2:-1]]
            v[k]=x
        result.append(v)
    return validate_steps(result)

def csv_dedup(s,ws,c,path):
    p=safe_path(require_ws(s,ws),path)
    if p.suffix.lower()!='.csv' or p.stat().st_size>min(c['max_file_mb']*MB,32*MB): raise ValueError('Only CSV up to 32 MiB')
    # SQLite temporary on disk (not Python set); full row equality, stable order.
    import sqlite3,tempfile
    from contextlib import closing
    quota=Quota(s.root,c)
    if p.stat().st_size*5>quota.left: raise ValueError('Insufficient estimated space for CSV dedup')
    counts={'input':0,'output':0,'duplicates':0}
    def make(out):
        with tempfile.TemporaryDirectory(dir=s.root) as td:
            with closing(sqlite3.connect(Path(td)/'seen.db')) as db:
                db.execute('PRAGMA cache_size=-2048'); db.execute('CREATE TABLE seen(row TEXT PRIMARY KEY) WITHOUT ROWID')
                with p.open(encoding='utf-8-sig',newline='') as f,out.open('x',encoding='utf-8-sig',newline='') as o:
                    reader=csv.reader(f); writer=csv.writer(o)
                    for row in reader:
                        counts['input']+=1
                        key=json.dumps(row,ensure_ascii=False,separators=(',',':'))
                        if db.execute('INSERT OR IGNORE INTO seen VALUES(?)',(key,)).rowcount:
                            writer.writerow(row); counts['output']+=1
                with out.open(encoding='utf-8-sig',newline='') as f:
                    actual=sum(1 for _ in csv.reader(f))
                if actual!=counts['output'] or db.execute('SELECT count(*) FROM seen').fetchone()[0]!=actual: raise RuntimeError('Output verification failed')
    original=digest(p); out=write_output(s,c,'dedup.csv',make)
    if digest(p)!=original: raise RuntimeError('Source unexpectedly changed')
    counts['duplicates']=counts['input']-counts['output']; return {'output':out,'counts':counts,'verification':'Output row count checked; source SHA-256 unchanged. CSV exact rows, no XLSX styling.'}

def replace_text(s,ws,c,path,old,new,count):
    p=safe_path(require_ws(s,ws),path)
    if p.stat().st_size>2*MB or not old: raise ValueError('UTF-8 text <= 2 MiB and non-empty match required')
    raw=p.read_bytes(); text=raw.decode('utf-8'); actual=text.count(old)
    if actual!=count: raise ValueError(f'Expected {count} exact matches; found {actual}. No change made.')
    modified=text.replace(old,new); expected=modified.encode('utf-8')
    if p.suffix=='.py': ast.parse(modified)
    if p.suffix=='.json': json.loads(modified)
    def make(out):
        out.write_bytes(expected)
        if out.read_bytes()!=expected or p.read_bytes()!=raw: raise RuntimeError('Verification failed')
    out=write_output(s,c,p.name,make)
    return {'output':out,'matched':count,'verification':'Exact output and unchanged source checked. Python/JSON syntax if applicable; no runtime test.'}

def execute_steps(s,ws,c,steps):
    results=[]
    for step in validate_steps(steps):
        t=step['tool']; a={k:v for k,v in step.items() if k!='tool'}
        try:
            if t=='inventory': r=inventory(s,ws)
            elif t=='duplicates': r=duplicates(s,ws)
            elif t=='audit': r=audit(s,ws)
            elif t=='export_report': r={'output':export_report(s,ws,c)}
            elif t=='search': r=s.search(a['query'],ws,8)
            elif t=='calc': r=calc(a['expression'])
            elif t=='csv_dedup': r=csv_dedup(s,ws,c,**a)
            elif t=='replace_text': r=replace_text(s,ws,c,**a)
            results.append({'tool':t,'status':'completed','result':r})
        except Exception as e:
            results.append({'tool':t,'status':'failed','error':str(e)}); break
    return results

def create_plan(s,steps,ws):
    steps=validate_steps(steps); i=uuid.uuid4().hex[:12]
    s.run('INSERT INTO plans VALUES(?,?,?,?,?)',(i,json.dumps(steps,ensure_ascii=False),'pending',time.time(),ws)); return {'plan_id':i,'steps':steps,'status':'pending','approval':'Use /approve '+i+' only after reviewing all steps.'}

def approve(s,i,c,ws):
    row=s.db.execute('SELECT * FROM plans WHERE id=?',(i,)).fetchone()
    if not row or row['status']!='pending' or row['ws']!=ws: raise ValueError('Plan not pending or workspace mismatch')
    s.run("UPDATE plans SET status='running' WHERE id=?",(i,))
    results=execute_steps(s,ws,c,json.loads(row['manifest'])); status='completed' if all(x['status']=='completed' for x in results) else 'failed'
    s.run('UPDATE plans SET status=? WHERE id=?',(status,i)); s.event('plan-'+status,i)
    if status=='completed': s.add_chunk('experience',i,ws or 'global',json.dumps({'steps':json.loads(row['manifest']),'status':'tools completed; evaluate domain outcome separately'},ensure_ascii=False))
    return {'plan_id':i,'status':status,'results':results}
