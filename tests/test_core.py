import ast, csv, json, os, tempfile, unittest, zipfile, tarfile, io, sys, threading, subprocess
from pathlib import Path
from nanoagent.store import Store,norm,load_config
from nanoagent.resources import DEFAULTS,validate,effective,recommended,hardware,launch_worker
from nanoagent.files import ingest,inventory,safe_parts,safe_path,audit,duplicates,export_report,extract_text
from nanoagent.skills import install,activate,import_package,export_skill,validate_steps,create_plan,approve,calc,substitute,csv_dedup,replace_text
from nanoagent.agent import dispatch,chat,make_skill,discover,download

class Core(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name); self.root=self.base/'data'; self.s=Store(self.root); self.c=DEFAULTS.copy(); self.c.update(storage_mb=512,ram_mb=512,timeout=30,adaptive=False); self.chat=self.s.chat()
    def tearDown(self): self.s.close(); self.tmp.cleanup()
    def project(self):
        p=self.base/'project'; p.mkdir(); (p/'main.py').write_text('x = 1\n'); (p/'same.py').write_text('x = 1\n'); (p/'bad.py').write_text('x =\n'); (p/'test.json').write_text('{"x":1}'); (p/'data.csv').write_text('name,code\nali,1\nali,1\nreza,2\n'); (p/'guide.txt').write_text('معماری سامانه قلم با PHP',encoding='utf-8'); (p/'binary.exe').write_bytes(b'\x00\xff'); return ingest(self.s,p,self.c)[0]
    def test_cross_chat_memory(self):
        chat(self.s,self.c,self.chat,None,'/remember نام پروژه سپهر است'); b=self.s.chat(); r=chat(self.s,self.c,b,None,'/recall سپهر'); self.assertIn('نام پروژه سپهر',r); self.s.close(); self.s=Store(self.root); self.assertTrue(self.s.search('سپهر',None,kinds=['user-memory']))
    def test_farsi_normalization(self): self.assertEqual(norm('كاربري\u200cسيستم'),'کاربری سیستم')
    def test_no_model_claim(self):
        self.assertIn('مدل محلی',chat(self.s,self.c,self.chat,None,'یک مقاله بنویس')); self.assertTrue(self.s.rows('SELECT * FROM gaps'))
    def test_archive_zip_traversal(self):
        p=self.base/'a.zip'
        with zipfile.ZipFile(p,'w') as z: z.writestr('src/good.txt','hello unique token'); z.writestr('../escape.txt','bad'); z.writestr('C:/evil.txt','bad'); z.writestr('folder/CON.txt','bad')
        ws,r=ingest(self.s,p,self.c); rows=self.s.rows('SELECT * FROM files WHERE ws=?',(ws,)); self.assertEqual(sum(x['status']=='skipped' for x in rows),3); self.assertFalse((self.root/'workspaces'/ws/'escape.txt').exists()); self.assertTrue(self.s.search('unique',ws))
    def test_archive_nested(self):
        inner=io.BytesIO();
        with zipfile.ZipFile(inner,'w') as z: z.writestr('child.txt','nestedcontent')
        p=self.base/'outer.zip'
        with zipfile.ZipFile(p,'w') as z: z.writestr('inner.zip',inner.getvalue())
        ws,_=ingest(self.s,p,self.c); self.assertTrue(self.s.search('nestedcontent',ws)); self.assertEqual(len(self.s.rows('SELECT * FROM files WHERE ws=?',(ws,))),3)
    def test_tar_link_denied(self):
        p=self.base/'bad.tar'
        with tarfile.open(p,'w') as z:
            t=tarfile.TarInfo('link'); t.type=tarfile.SYMTYPE; t.linkname='../../escape'; z.addfile(t)
            t=tarfile.TarInfo('ok.txt'); b=b'valid'; t.size=len(b); z.addfile(t,io.BytesIO(b))
        ws,_=ingest(self.s,p,self.c); self.assertTrue(self.s.rows("SELECT * FROM files WHERE ws=? AND status='skipped'",(ws,))); self.assertTrue(self.s.search('valid',ws))
    def test_zip_bomb_ratio(self):
        p=self.base/'bomb.zip'
        with zipfile.ZipFile(p,'w',compression=zipfile.ZIP_DEFLATED) as z: z.writestr('huge.txt',b'x'*2*1024*1024)
        ws,_=ingest(self.s,p,self.c); self.assertTrue(self.s.rows("SELECT * FROM files WHERE ws=? AND status='skipped'",(ws,)))
    def test_project_inventory_audit_duplicates(self):
        ws=self.project(); r=inventory(self.s,ws); self.assertEqual(sum(x['count'] for x in r['counts']),7); a=audit(self.s,ws); self.assertEqual(a['error_count'],1); self.assertEqual(a['checked_python_json'],4); self.assertEqual(duplicates(self.s,ws)[0]['count'],2); report=Path(export_report(self.s,ws,self.c)); self.assertEqual(len(report.read_text(encoding='utf-8').splitlines()),8)
    def test_scope(self):
        ws=self.project(); self.assertTrue(self.s.search('معماری',ws)); self.assertFalse(self.s.search('معماری',None))
    def test_incremental_hash(self):
        ws=self.project(); p=self.base/'second'; p.mkdir(); (p/'new.txt').write_text('معماری سامانه قلم با PHP',encoding='utf-8'); w,_=ingest(self.s,p,self.c); self.assertIn('Reused SHA-256',self.s.rows('SELECT note FROM files WHERE ws=?',(w,))[0]['note']); self.assertTrue(self.s.search('معماری',w))
    def test_text_cap(self):
        p=self.base/'big.txt'; p.write_text('a'*3000); c=dict(self.c,max_text_chars=1000); ws,_=ingest(self.s,p,c); self.assertEqual(self.s.rows('SELECT status FROM files WHERE ws=?',(ws,))[0]['status'],'partial')
    def test_docx_xml(self):
        p=self.base/'x.docx'
        with zipfile.ZipFile(p,'w') as z: z.writestr('word/document.xml','<w:document xmlns:w="urn:w"><w:p><w:r><w:t>hello word</w:t></w:r></w:p></w:document>')
        ws,_=ingest(self.s,p,self.c); self.assertTrue(self.s.search('word',ws))
    def test_xlsx_xml(self):
        p=self.base/'x.xlsx'
        with zipfile.ZipFile(p,'w') as z: z.writestr('xl/sharedStrings.xml','<sst><si><t>customer</t></si></sst>'); z.writestr('xl/worksheets/sheet1.xml','<worksheet><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><f>SUM(A1)</f><v>3</v></c></row></sheetData></worksheet>')
        ws,_=ingest(self.s,p,self.c); hits=self.s.search('customer',ws); self.assertTrue(hits); self.assertIn('formula=SUM(A1)',hits[0]['body'])
    def test_csv_output_verified(self):
        ws=self.project(); p=self.root/'workspaces'/ws/'data.csv'; old=p.read_bytes(); r=csv_dedup(self.s,ws,self.c,'data.csv'); self.assertEqual(r['counts'],{'input':4,'output':3,'duplicates':1}); self.assertEqual(p.read_bytes(),old); self.assertTrue(Path(r['output']).exists())
    def test_replace_preserves_original(self):
        ws=self.project(); r=replace_text(self.s,ws,self.c,'main.py','1','2',1); self.assertEqual(Path(r['output']).read_text(),'x = 2\n'); self.assertEqual((self.root/'workspaces'/ws/'main.py').read_text(),'x = 1\n'); self.assertRaises(ValueError,replace_text,self.s,ws,self.c,'main.py','notfound','2',1)
    def test_plan_requires_approval_and_workspace(self):
        ws=self.project(); p=create_plan(self.s,[{'tool':'csv_dedup','path':'data.csv'}],ws); self.assertFalse(list((self.root/'outputs').iterdir())); self.assertRaises(ValueError,approve,self.s,p['plan_id'],self.c,None); r=approve(self.s,p['plan_id'],self.c,ws); self.assertEqual(r['status'],'completed'); self.assertRaises(ValueError,approve,self.s,p['plan_id'],self.c,ws)
    def test_plan_fails_closed(self):
        ws=self.project(); p=create_plan(self.s,[{'tool':'replace_text','path':'main.py','old':'missing','new':'x','count':1},{'tool':'export_report'}],ws); r=approve(self.s,p['plan_id'],self.c,ws); self.assertEqual(r['status'],'failed'); self.assertEqual(len(r['results']),1)
    def test_skill_template_export_import(self):
        m=make_skill(self.s,self.c,'ممیزی پروژه'); self.assertEqual(m['status'],'draft'); key=m['id']; activate(self.s,key); p=export_skill(self.s,key,self.c); r=import_package(self.s,p,self.c); self.assertEqual(r['id'],key)
    def test_skill_reject_shell(self):
        self.assertRaises(ValueError,validate_steps,[{'tool':'shell','command':'echo hi'}]); self.assertRaises(ValueError,validate_steps,[{'tool':'csv_dedup','path':'../x'}]); self.assertRaises(ValueError,substitute,[{'tool':'csv_dedup','path':'${path}'}],{'path':'../x'})
    def test_calc(self):
        self.assertEqual(calc('(2+3)*4'),20); self.assertRaises(ValueError,calc,'__import__("os")'); self.assertRaises(ValueError,calc,'2**1000')
    def test_online_default_denied(self):
        self.assertRaises(ValueError,discover,self.c,'agent'); self.assertRaises(ValueError,download,self.s,self.c,'https://github.com/a/b','0'*64)
    def test_resource_caps(self):
        h={'total_mb':8192,'available_mb':600,'logical_cores':8,'free_disk_mb':12000,'cpu_load':90,'plugged':False,'battery':15}; c=effective(dict(self.c,adaptive=True,model='x',threads=8,ram_mb=1024),h); self.assertEqual(c['cpu_percent'],5); self.assertEqual(c['ram_mb'],344); self.assertEqual(c['threads'],1); self.assertEqual(c['model'],''); self.assertRaises(ValueError,validate,{'cpu_percent':0})
    def test_worker_real(self):
        r=launch_worker(self.root,{'op':'chat','chat':self.chat,'text':'/calc 2*6'},self.c); self.assertTrue(r['ok'],r); self.assertEqual(r['result'],'12')
    def test_no_model_plan_manual(self):
        r=chat(self.s,self.c,self.chat,None,'/plan [{"tool":"calc","expression":"5+4"}]'); p=json.loads(r); r=chat(self.s,self.c,self.chat,None,'/approve '+p['plan_id']); self.assertEqual(json.loads(r)['results'][0]['result'],9)
    def test_capture(self):
        r=dispatch(self.root,self.c,{'op':'capture','text':'sample secretless text','title':'Clipboard'}); self.assertEqual(r['characters'],22); self.assertTrue(self.s.search('secretless'))
    def test_paths(self):
        for p in ('../x','C:/x','/x','a/../b','a/CON.txt','a/a.','a/x:y','a//b'):
            with self.subTest(p=p): self.assertRaises(ValueError,safe_parts,p)
    def test_unknown_format(self):
        p=self.base/'x.rar'; p.write_bytes(b'Rar!'); ws,_=ingest(self.s,p,self.c); self.assertEqual(self.s.rows('SELECT status FROM files WHERE ws=?',(ws,))[0]['status'],'metadata-only')
    def test_backup_reopen(self):
        import sqlite3
        self.s.message(self.chat,'user','backup marker'); p=dispatch(self.root,self.c,{'op':'backup'}); db=sqlite3.connect(p)
        try: self.assertEqual(db.execute('SELECT body FROM messages').fetchone()[0],'backup marker')
        finally: db.close()
    def test_recursive_parent_rejected(self):
        self.assertRaises(ValueError,ingest,self.s,self.base,self.c)
    def test_pptx_xml(self):
        p=self.base/'slides.pptx'
        with zipfile.ZipFile(p,'w') as z: z.writestr('ppt/slides/slide1.xml','<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:p><a:r><a:t>presentation text</a:t></a:r></a:p></p:sld>')
        ws,_=ingest(self.s,p,self.c); self.assertTrue(self.s.search('presentation',ws))
    def test_pdf_optional(self):
        try: from pypdf import PdfWriter
        except ImportError: self.skipTest('pypdf optional dependency missing')
        from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject
        p=self.base/'sample.pdf'; w=PdfWriter(); page=w.add_blank_page(width=300,height=200); font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')}); page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):w._add_object(font)})}); stream=DecodedStreamObject(); stream.set_data(b'BT /F1 12 Tf 30 100 Td (offline pdf text) Tj ET'); page[NameObject('/Contents')]=w._add_object(stream); w.write(p)
        ws,_=ingest(self.s,p,self.c); self.assertTrue(self.s.search('offline',ws))
    def test_removed_skill(self):
        r=dispatch(self.root,self.c,{'op':'install_catalog','id':'syntax-check'}); dispatch(self.root,self.c,{'op':'remove_skill','id':r['id']}); self.assertFalse(self.s.rows('SELECT id FROM skills'))
    def test_recall_does_not_echo_request_as_evidence(self):
        r=chat(self.s,self.c,self.chat,None,'/recall uniquemissingword'); self.assertIn('پیدا نشد',r)
    def test_config_init(self):
        c=load_config(self.root); self.assertTrue((self.root/'config.json').exists()); self.assertFalse(c['online_discovery']); self.assertEqual(c,load_config(self.root))

if __name__=='__main__': unittest.main()
