import json, os, re, sqlite3, time, uuid
from pathlib import Path
from .resources import DEFAULTS, validate, recommended, hardware

def norm(s):
    return str(s).translate(str.maketrans({'ي':'ی','ك':'ک','ى':'ی','\u200c':' ','\u200f':' '})).lower()

def terms(s): return list(dict.fromkeys(re.findall(r'[^\W_]+',norm(s),re.UNICODE)))[:20]

def data_root():
    return Path(os.getenv('NANOAGENT_HOME') or (Path(os.getenv('LOCALAPPDATA',Path.home()))/'ArnikaNanoAgent' if os.name=='nt' else Path.home()/'.local/share/arnika-nanoagent'))

def atomic_json(p,x):
    temp=p.with_suffix('.tmp'); temp.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8'); os.replace(temp,p)

def load_config(root):
    p=root/'config.json'
    if p.exists(): return validate(json.loads(p.read_text(encoding='utf-8')))
    c=DEFAULTS.copy(); c.update(recommended(hardware(root))); atomic_json(p,c); return c

class Store:
    def __init__(self,root):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=True)
        for n in ('workspaces','outputs','packages'): (self.root/n).mkdir(exist_ok=True)
        self.db=sqlite3.connect(self.root/'nano.db',timeout=20); self.db.row_factory=sqlite3.Row
        self.db.executescript('''PRAGMA journal_mode=WAL; PRAGMA busy_timeout=20000; PRAGMA foreign_keys=ON; PRAGMA cache_size=-4096;
        CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,title TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,chat TEXT REFERENCES chats(id),role TEXT,body TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY,name TEXT,created REAL,status TEXT);
        CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,ws TEXT REFERENCES workspaces(id),path TEXT,bytes INTEGER,sha TEXT,status TEXT,note TEXT,UNIQUE(ws,path));
        CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY,kind TEXT,ref TEXT,scope TEXT,body TEXT,normalized TEXT);
        CREATE VIRTUAL TABLE IF NOT EXISTS search_idx USING fts5(normalized,content='chunks',content_rowid='id',tokenize='unicode61');
        CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN INSERT INTO search_idx(rowid,normalized) VALUES(new.id,new.normalized); END;
        CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN INSERT INTO search_idx(search_idx,rowid,normalized) VALUES('delete',old.id,old.normalized); END;
        CREATE TABLE IF NOT EXISTS skills(id TEXT PRIMARY KEY,manifest TEXT,status TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,manifest TEXT,status TEXT,created REAL,ws TEXT);
        CREATE TABLE IF NOT EXISTS gaps(id INTEGER PRIMARY KEY,request TEXT,reason TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,kind TEXT,detail TEXT,created REAL);
        '''); self.db.commit()
    def close(self): self.db.close()
    def rows(self,sql,args=()): return [dict(x) for x in self.db.execute(sql,args)]
    def run(self,sql,args=()):
        cur=self.db.execute(sql,args); self.db.commit(); return cur.lastrowid
    def add_chunk(self,kind,ref,scope,body):
        if not body.strip(): return
        for i in range(0,len(body),1800):
            chunk=body[max(0,i-120):i+1800]
            self.db.execute('INSERT INTO chunks(kind,ref,scope,body,normalized) VALUES(?,?,?,?,?)',(kind,ref,scope,chunk,norm(chunk)))
        self.db.commit()
    def chat(self,title='گفتگوی جدید'):
        i=uuid.uuid4().hex[:12]; self.run('INSERT INTO chats VALUES(?,?,?)',(i,title,time.time())); return i
    def message(self,chat,role,body):
        i=self.run('INSERT INTO messages(chat,role,body,created) VALUES(?,?,?,?)',(chat,role,body,time.time()))
        if role=='user':
            self.run("UPDATE chats SET title=? WHERE id=? AND title='گفتگوی جدید'",(body[:55],chat))
        # Store assistant output as conversation evidence, not verified knowledge.
        self.add_chunk('chat',f'{chat}/{i}/{role}','global',body)
    def search(self,q,scope=None,limit=8,kinds=None):
        ts=terms(q)
        if not ts: return []
        sql='SELECT c.kind,c.ref,c.scope,c.body FROM search_idx JOIN chunks c ON c.id=search_idx.rowid WHERE search_idx MATCH ?'; args=[' OR '.join('"'+t+'"' for t in ts)]
        if scope: sql+=' AND c.scope IN (?,?)'; args+=['global',scope]
        else: sql+=' AND c.scope=?'; args+=['global']
        if kinds: sql+=' AND c.kind IN ('+','.join('?' for _ in kinds)+')'; args+=list(kinds)
        sql+=' ORDER BY bm25(search_idx) LIMIT ?'; args+=[min(50,max(1,int(limit)))]
        return self.rows(sql,args)
    def event(self,kind,detail): self.run('INSERT INTO events(kind,detail,created) VALUES(?,?,?)',(kind,str(detail)[:4000],time.time()))
    def gap(self,request,reason): self.run('INSERT INTO gaps(request,reason,created) VALUES(?,?,?)',(request[:4000],reason[:1000],time.time()))
