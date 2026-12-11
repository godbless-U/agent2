import json, os, queue, threading, tkinter as tk
from pathlib import Path
from tkinter import ttk,filedialog,messagebox,simpledialog
from .store import Store,data_root,load_config,atomic_json
from .resources import hardware,recommended,validate,launch_worker
from .windows import foreground
from .agent import HELP

BG='#f5f7fb'; INK='#16263b'; BLUE='#245fa8'; MUTED='#50647b'
class App:
    def __init__(self,home=None):
        self.home=Path(home or data_root()); self.store=Store(self.home); self.config=load_config(self.home)
        self.root=tk.Tk(); self.root.title('Arnika NanoAgent Evo | 0.1.0'); self.root.geometry('1100x730'); self.root.minsize(820,560); self.root.configure(bg=BG)
        self.root.protocol('WM_DELETE_WINDOW',self.close); self.busy=False; self.cancel=threading.Event(); self.q=queue.Queue(); self.callback=None; self.chats=[]; self.workspaces=[]; self.skill_ids=[]; self.catalog_ids=[]; self.floatwin=None; self.capture_target=(0,'')
        self.style=ttk.Style(); self.style.theme_use('clam'); self.style.configure('.',font=('Segoe UI',10),background=BG,foreground=INK); self.style.configure('TButton',padding=6); self.style.configure('Accent.TButton',background=BLUE,foreground='white'); self.style.configure('TNotebook.Tab',padding=(13,7)); self.style.configure('Header.TLabel',font=('Segoe UI',19,'bold')); self.style.configure('Muted.TLabel',foreground=MUTED)
        head=ttk.Frame(self.root,padding=(16,10)); head.pack(fill='x'); ttk.Label(head,text='Arnika NanoAgent Evo',style='Header.TLabel').pack(side='left'); self.net=ttk.Label(head,style='Muted.TLabel'); self.net.pack(side='right')
        self.nb=ttk.Notebook(self.root); self.nb.pack(fill='both',expand=True,padx=12,pady=4)
        self.chat_page=ttk.Frame(self.nb,padding=8); self.file_page=ttk.Frame(self.nb,padding=8); self.skill_page=ttk.Frame(self.nb,padding=8); self.settings=ttk.Frame(self.nb,padding=8)
        for page,name in [(self.chat_page,'گفتگو | Chat'),(self.file_page,'فایل‌ها | Files'),(self.skill_page,'NanoHub | اسکیل‌ها'),(self.settings,'منابع و تنظیمات')]: self.nb.add(page,text=name)
        footer=ttk.Frame(self.root,padding=(12,6)); footer.pack(fill='x'); self.status=tk.StringVar(value='آماده • پردازش محلی'); ttk.Label(footer,textvariable=self.status).pack(side='left'); ttk.Button(footer,text='توقف وظیفه',command=self.stop).pack(side='right'); ttk.Button(footer,text='دستیار شناور',command=self.toggle_float).pack(side='right',padx=6)
        self.build_chat(); self.build_files(); self.build_skills(); self.build_settings(); self.refresh(); self.root.bind('<Control-Shift-space>',lambda e:self.toggle_float()); self.root.bind('<Control-Return>',lambda e:self.send())
        if not self.chats: self.new_chat()
    def text(self,parent,height=10):
        frame=ttk.Frame(parent); frame.pack(fill='both',expand=True,pady=4); t=tk.Text(frame,wrap='word',height=height,font=('Segoe UI',11),bg='white',fg=INK,relief='flat',padx=10,pady=8,undo=False); bar=ttk.Scrollbar(frame,orient='vertical',command=t.yview); t.configure(yscrollcommand=bar.set); t.pack(side='left',fill='both',expand=True); bar.pack(side='right',fill='y'); t.tag_configure('fa',justify='right'); return t
    def put(self,t,value,append=False):
        t.config(state='normal');
        if not append: t.delete('1.0','end')
        t.insert('end',str(value)+'\n','fa'); t.see('end'); t.config(state='disabled')
    def row(self,p): f=ttk.Frame(p); f.pack(fill='x',pady=3); return f
    def build_chat(self):
        side=ttk.Frame(self.chat_page,width=230); side.pack(side='left',fill='y',padx=(0,10)); ttk.Button(side,text='+ گفتگوی جدید',style='Accent.TButton',command=self.new_chat).pack(fill='x'); self.chatlist=tk.Listbox(side,width=27,exportselection=False,font=('Segoe UI',10)); self.chatlist.pack(fill='both',expand=True,pady=6); self.chatlist.bind('<<ListboxSelect>>',lambda e:self.show_chat()); ttk.Button(side,text='راهنمای دستورات',command=lambda:self.put(self.transcript,HELP,True)).pack(fill='x'); ttk.Button(side,text='پشتیبان حافظه',command=lambda:self.task({'op':'backup'},lambda r:messagebox.showinfo('Backup',r))).pack(fill='x',pady=4); ttk.Button(side,text='پوشه خروجی‌ها',command=lambda:self.open_dir(self.home/'outputs')).pack(fill='x',pady=4)
        main=ttk.Frame(self.chat_page); main.pack(fill='both',expand=True); row=self.row(main); ttk.Label(row,text='پروژه فعال:').pack(side='right'); self.ws=tk.StringVar(); self.wsbox=ttk.Combobox(row,textvariable=self.ws,state='readonly',width=40); self.wsbox.pack(side='right',padx=5); self.wsbox.bind('<<ComboboxSelected>>',lambda e:self.show_files()); ttk.Button(row,text='بارگذاری فایل',command=lambda:self.choose_import(False)).pack(side='left'); ttk.Button(row,text='پوشه',command=lambda:self.choose_import(True)).pack(side='left',padx=3)
        self.transcript=self.text(main,20); self.transcript.config(state='disabled'); ttk.Label(main,text='دستور خود را بنویسید • Ctrl+Enter برای ارسال • /help',style='Muted.TLabel').pack(anchor='e')
        self.input=tk.Text(main,height=4,wrap='word',font=('Segoe UI',11),padx=8,pady=6); self.input.pack(fill='x'); self.input.tag_configure('fa',justify='right'); self.input.bind('<KeyRelease>',lambda e:self.input.tag_add('fa','1.0','end')); row=self.row(main); ttk.Button(row,text='ارسال / تحلیل',style='Accent.TButton',command=self.send).pack(side='right'); ttk.Button(row,text='چسباندن متن انتخاب‌شده',command=self.paste_capture).pack(side='right',padx=4); ttk.Button(row,text='طرح اجرا /plan',command=lambda:self.prefix('/plan ')).pack(side='left'); ttk.Button(row,text='تأیید طرح',command=self.approve_dialog).pack(side='left',padx=4)
    def build_files(self):
        row=self.row(self.file_page); ttk.Button(row,text='ورود فایل یا ZIP/TAR',command=lambda:self.choose_import(False)).pack(side='left'); ttk.Button(row,text='ورود پوشه',command=lambda:self.choose_import(True)).pack(side='left'); ttk.Button(row,text='گزارش کامل',command=lambda:self.chat_command('/report')).pack(side='left'); ttk.Button(row,text='ممیزی ایستا',command=lambda:self.chat_command('/audit')).pack(side='left'); ttk.Button(row,text='تکراری‌ها',command=lambda:self.chat_command('/duplicates')).pack(side='left'); ttk.Button(row,text='تازه‌سازی',command=self.show_files).pack(side='right'); ttk.Label(self.file_page,text='فهرست براساس پروژه فعال در تب گفتگو. وضعیت‌های ناقص و خطاها صریحاً نمایش داده می‌شوند.',style='Muted.TLabel').pack(anchor='e')
        treeframe=ttk.Frame(self.file_page); treeframe.pack(fill='both',expand=True); self.filetree=ttk.Treeview(treeframe,columns=('path','bytes','status','note'),show='headings',height=18)
        for name,title,width in [('path','مسیر فایل',320),('bytes','بایت',75),('status','وضعیت',100),('note','توضیح',300)]: self.filetree.heading(name,text=title); self.filetree.column(name,width=width,stretch=name in ('path','note'))
        sc=ttk.Scrollbar(treeframe,command=self.filetree.yview); self.filetree.configure(yscrollcommand=sc.set); self.filetree.pack(side='left',fill='both',expand=True); sc.pack(side='right',fill='y'); self.fileinfo=ttk.Label(self.file_page,text=''); self.fileinfo.pack(anchor='e',pady=6)
    def build_skills(self):
        row=self.row(self.skill_page); self.query=ttk.Entry(row,width=45); self.query.pack(side='left',fill='x',expand=True); ttk.Button(row,text='جستجوی محلی',command=self.find_catalog).pack(side='left'); ttk.Button(row,text='جستجوی GitHub (آنلاین)',command=self.discover).pack(side='left'); ttk.Button(row,text='ساخت اسکیل',command=self.create_skill).pack(side='right'); row=self.row(self.skill_page); ttk.Button(row,text='ورود JSON/ZIP/SKILL.md',command=self.import_skill).pack(side='left'); ttk.Button(row,text='دریافت با SHA-256',command=self.download).pack(side='left'); ttk.Button(row,text='بازخوانی',command=self.refresh_skills).pack(side='right')
        pane=ttk.Panedwindow(self.skill_page,orient='horizontal'); pane.pack(fill='both',expand=True); left=ttk.Frame(pane); right=ttk.Frame(pane); pane.add(left,weight=1); pane.add(right,weight=2); ttk.Label(left,text='کاتالوگ داخلی (افزونه‌های داده‌ای)').pack(anchor='e'); self.catlist=tk.Listbox(left,height=6,exportselection=False); self.catlist.pack(fill='both',expand=True); ttk.Button(left,text='نصب مورد انتخابی',command=self.install_catalog).pack(fill='x'); ttk.Label(left,text='مهارت‌های نصب‌شده و نسخه‌ها').pack(anchor='e',pady=5); self.skilllist=tk.Listbox(left,height=8,exportselection=False); self.skilllist.pack(fill='both',expand=True); self.skilllist.bind('<<ListboxSelect>>',lambda e:self.skill_detail()); row=self.row(left); ttk.Button(row,text='فعال',command=lambda:self.change_skill('activate_skill')).pack(side='left'); ttk.Button(row,text='غیرفعال',command=lambda:self.change_skill('disable_skill')).pack(side='left'); ttk.Button(row,text='اجرا',command=self.run_skill).pack(side='left'); ttk.Button(row,text='خروجی ZIP',command=lambda:self.change_skill('export_skill')).pack(side='left'); ttk.Button(left,text='حذف نسخه انتخابی',command=lambda:self.change_skill('remove_skill')).pack(fill='x'); self.skillout=self.text(right,20); self.put(self.skillout,'پلاگین‌های این نسخه گردش‌کارهای محدود هستند؛ افزونه‌های اجرایی یا MCP ناشناس نصب نمی‌شوند.')
    def build_settings(self):
        top=self.row(self.settings); ttk.Button(top,text='تحلیل مجدد دستگاه',command=self.analyze).pack(side='left'); ttk.Button(top,text='پیشنهاد خودکار',command=self.auto).pack(side='left'); ttk.Button(top,text='Eco / Balanced',command=self.presets).pack(side='left'); ttk.Button(top,text='بنچمارک سبک',command=lambda:self.task({'op':'benchmark'},lambda x:self.put(self.hardout,json.dumps(x,ensure_ascii=False,indent=2)))).pack(side='left'); ttk.Button(top,text='ذخیره تنظیمات',style='Accent.TButton',command=self.save_config).pack(side='right')
        wrap=ttk.Frame(self.settings); wrap.pack(fill='both',expand=True); form=ttk.Frame(wrap); form.pack(side='left',fill='both',expand=True,padx=(0,8)); right=ttk.Frame(wrap); right.pack(side='right',fill='both',expand=True); self.vars={}
        fields=[('cpu_percent','سقف CPU کل worker (%)'),('ram_mb','سقف حافظه worker (MiB)'),('threads','تعداد رشته مدل'),('storage_mb','بودجه فایل/خروجی (MiB)'),('timeout','مهلت هر کار (ثانیه)'),('context','Context مدل (توکن)'),('tokens','سقف توکن پاسخ'),('max_file_mb','سقف هر فایل (MiB)'),('max_files','حداکثر ورودی فایل'),('max_text_chars','سقف متن هر فایل'),('max_depth','عمق فایل فشرده')]
        for i,(key,label) in enumerate(fields):
            var=tk.StringVar(value=str(self.config[key])); self.vars[key]=var; ttk.Label(form,text=label).grid(row=i,column=0,sticky='w',pady=2); ttk.Entry(form,textvariable=var,width=12).grid(row=i,column=1,sticky='ew',padx=6)
        j=len(fields)
        for key,label in [('adaptive','تنظیم تطبیقی بدون افزایش سقف'),('battery_saver','حالت صرفه‌جویی باتری'),('online_discovery','اجازه اختیاری کشف آنلاین GitHub')]:
            v=tk.BooleanVar(value=self.config[key]); self.vars[key]=v; ttk.Checkbutton(form,text=label,variable=v).grid(row=j,column=0,columnspan=3,sticky='w',pady=2); j+=1
        for key,label in [('llama','llama-cli CPU-only'),('model','مدل GGUF محلی'),('ocr','Tesseract اختیاری'),('archive_lib','libarchive DLL/SO اختیاری')]:
            v=tk.StringVar(value=self.config[key]); self.vars[key]=v; ttk.Label(form,text=label).grid(row=j,column=0,sticky='w'); ttk.Entry(form,textvariable=v,width=22).grid(row=j,column=1,sticky='ew'); ttk.Button(form,text='...',command=lambda v=v:self.select_path(v)).grid(row=j,column=2); j+=1
        ttk.Label(form,text='GPU inference: OFF • no host • no API',style='Muted.TLabel').grid(row=j,column=0,columnspan=3,sticky='w',pady=6); form.columnconfigure(1,weight=1)
        self.hardout=self.text(right,20); self.analyze()
    def select_path(self,v):
        p=filedialog.askopenfilename(parent=self.root)
        if p: v.set(p)
    def analyze(self):
        h=hardware(self.home); msg={'device':h,'suggested':recommended(h),'last_task':getattr(self,'last_telemetry',{}),'enforcement':'Windows: worker Job CPU hard cap and commit memory; GUI separate. Linux: per-process address-space limit; CPU priority advisory. Storage checks for file operations, not all data.'}; self.put(self.hardout,json.dumps(msg,ensure_ascii=False,indent=2))
    def auto(self):
        h=hardware(self.home)
        for k,v in recommended(h).items(): self.vars[k].set(str(v))
        self.analyze(); self.status.set('تنظیمات پیشنهادی آماده است؛ ذخیره را بزنید.')
    def presets(self):
        v=simpledialog.askstring('Resource preset','UltraEco / Eco / Balanced / RAM% (مثلا 15%)',parent=self.root)
        if not v: return
        h=hardware(self.home); base=h['total_mb'] or 4096; key=v.strip().lower()
        if key.endswith('%'):
            try: pct=float(key[:-1]); assert 1<=pct<=75
            except (ValueError,AssertionError): return messagebox.showerror('RAM','Enter 1..75%')
            self.vars['ram_mb'].set(str(max(128,min(65536,int(base*pct/100)))))
        elif key in ('ultraeco','eco','balanced'):
            cpu,pct,threads={'ultraeco':(5,5,1),'eco':(10,10,1),'balanced':(20,20,2)}[key]; self.vars['cpu_percent'].set(str(cpu)); self.vars['ram_mb'].set(str(max(128,min(65536,int(base*pct/100))))); self.vars['threads'].set(str(min(threads,h['logical_cores'])))
        else: return messagebox.showwarning('Preset','Unknown preset')
        self.status.set('بودجه پیشنهادی آماده است؛ ذخیره کنید.')
    def save_config(self):
        if self.busy: return messagebox.showwarning('Busy','ابتدا کار جاری را متوقف کنید.')
        try:
            c=validate({k:v.get() for k,v in self.vars.items()})
            if c['online_discovery'] and not self.config['online_discovery'] and not messagebox.askyesno('Network','فقط جستجوی صریح و دریافت بسته از GitHub اجازه اتصال دارد. ادامه؟'): return
            atomic_json(self.home/'config.json',c); self.config=c; self.refresh_net(); self.status.set('تنظیمات ذخیره شد.')
        except Exception as e: messagebox.showerror('Settings',str(e))
    def refresh_net(self): self.net.config(text='GPU inference: OFF | '+('Discovery opt-in' if self.config['online_discovery'] else 'Offline mode'))
    def active_ws(self): return self.ws.get().split(' | ',1)[0] if self.ws.get() and self.ws.get()!='بدون پروژه' else None
    def active_chat(self):
        idx=self.chatlist.curselection(); return self.chats[idx[0]]['id'] if idx else None
    def refresh(self):
        current=self.active_chat(); oldws=self.active_ws(); self.chats=self.store.rows('SELECT * FROM chats ORDER BY created DESC'); self.chatlist.delete(0,'end')
        for i,c in enumerate(self.chats):
            self.chatlist.insert('end',c['title'])
            if c['id']==current: self.chatlist.selection_set(i)
        if self.chats and not self.chatlist.curselection(): self.chatlist.selection_set(0)
        self.workspaces=self.store.rows('SELECT * FROM workspaces ORDER BY created DESC'); vals=['بدون پروژه']+[x['id']+' | '+x['name'] for x in self.workspaces]; self.wsbox['values']=vals; self.ws.set(next((v for v in vals if v.startswith((oldws or 'NONE')+' | ')),vals[0])); self.show_chat(); self.show_files(); self.refresh_skills(); self.refresh_net()
    def new_chat(self):
        if self.busy: return
        i=self.store.chat(); self.refresh(); self.chatlist.selection_clear(0,'end'); self.chatlist.selection_set(next(j for j,c in enumerate(self.chats) if c['id']==i)); self.show_chat()
    def show_chat(self):
        chat=self.active_chat(); rows=self.store.rows('SELECT role,body FROM messages WHERE chat=? ORDER BY id DESC LIMIT 200',(chat,)) if chat else []; self.put(self.transcript,'')
        for r in reversed(rows): self.put(self.transcript,('شما' if r['role']=='user' else 'NanoAgent')+'\n'+r['body']+'\n',True)
        if not rows: self.put(self.transcript,'سلام! به NanoAgent خوش آمدید. مدل GGUF را در تنظیمات معرفی کنید یا /help را وارد کنید.')
    def show_files(self):
        self.filetree.delete(*self.filetree.get_children()); ws=self.active_ws()
        if not ws: self.fileinfo.config(text='پروژه‌ای انتخاب نشده'); return
        for r in self.store.rows('SELECT path,bytes,status,note FROM files WHERE ws=? ORDER BY path LIMIT 1000',(ws,)): self.filetree.insert('','end',values=tuple(r.values()))
        n=self.store.rows('SELECT count(*) n FROM files WHERE ws=?',(ws,))[0]['n']; self.fileinfo.config(text=f'{n} رکورد؛ حداکثر ۱۰۰۰ مورد در جدول، گزارش کامل در /report')
    def task(self,req,cb):
        if self.busy: messagebox.showinfo('Busy','تنها یک وظیفه هم‌زمان مجاز است.'); return
        self.busy=True; self.cancel.clear(); self.callback=cb; self.status.set('در حال پردازش محلی • قابل توقف'); req.setdefault('ws',self.active_ws()); config=self.config.copy()
        def run():
            try: self.q.put(launch_worker(self.home,req,config,self.cancel))
            except BaseException as e: self.q.put({'ok':False,'error':str(e)})
        threading.Thread(target=run,daemon=True).start(); self.root.after(150,self.poll)
    def poll(self):
        try:
            res=self.q.get_nowait(); self.busy=False; self.status.set('آماده' if res.get('ok') else 'وظیفه کامل نشد'); cb=self.callback; self.callback=None; self.refresh()
            self.last_telemetry=res.get('telemetry',{})
            if self.last_telemetry: self.status.set(f"{self.last_telemetry['seconds']}s | worker RSS sample: {self.last_telemetry['sampled_peak_rss_mib']} MiB")
            if res.get('ok'):
                if cb: cb(res['result'])
            else: messagebox.showerror('Task',res.get('error','Unknown error'))
        except queue.Empty:
            if self.busy: self.root.after(150,self.poll)
    def stop(self):
        if self.busy: self.cancel.set(); self.status.set('درخواست توقف ارسال شد...')
    def send(self):
        text=self.input.get('1.0','end-1c').strip()
        if text and not self.busy: self.input.delete('1.0','end'); self.chat_command(text)
    def chat_command(self,text):
        if self.busy: return
        cid=self.active_chat()
        if not cid: self.new_chat(); cid=self.active_chat()
        self.nb.select(self.chat_page); self.put(self.transcript,'شما\n'+text+'\n',True); self.task({'op':'chat','chat':cid,'text':text},lambda _:self.show_chat())
    def prefix(self,p): self.input.insert('1.0',p); self.input.focus_set()
    def approve_dialog(self):
        i=simpledialog.askstring('تأیید طرح','شناسه طرح را پس از بررسی دقیق مراحل وارد کنید:',parent=self.root)
        if i and messagebox.askyesno('Approve','طرح در پروژه فعلی با ابزارهای محدود اجرا شود؟'): self.chat_command('/approve '+i.strip())
    def choose_import(self,folder):
        if self.busy: return
        paths=[filedialog.askdirectory(parent=self.root)] if folder else list(filedialog.askopenfilenames(parent=self.root))
        paths=[p for p in paths if p]
        if not paths: return
        def step():
            if not paths: return
            p=paths.pop(0)
            def done(r):
                self.refresh(); self.ws.set(next((v for v in self.wsbox['values'] if v.startswith(r['workspace']+' | ')),'')); self.show_files(); self.nb.select(self.file_page); self.status.set('ورود انجام شد؛ وضعیت‌ها را بررسی کنید.'); self.root.after(50,step)
            self.task({'op':'import','path':p},done)
        step()
    def find_catalog(self): self.task({'op':'catalog','query':self.query.get()},self.populate_catalog)
    def populate_catalog(self,items):
        self.catalog_ids=[x['id'] for x in items]; self.catlist.delete(0,'end');
        for x in items: self.catlist.insert('end',x['name']+' | '+x['id'])
        self.put(self.skillout,json.dumps(items,ensure_ascii=False,indent=2))
    def install_catalog(self):
        idx=self.catlist.curselection()
        if idx: self.task({'op':'install_catalog','id':self.catalog_ids[idx[0]]},self.skill_result)
    def refresh_skills(self):
        rows=self.store.rows('SELECT id,status FROM skills ORDER BY id'); self.skill_ids=[r['id'] for r in rows]; self.skilllist.delete(0,'end')
        for r in rows: self.skilllist.insert('end',r['id']+' | '+r['status'])
    def selected_skill(self):
        idx=self.skilllist.curselection(); return self.skill_ids[idx[0]] if idx else None
    def skill_detail(self):
        k=self.selected_skill()
        if k: self.put(self.skillout,self.store.rows('SELECT manifest,status FROM skills WHERE id=?',(k,))[0]['manifest'])
    def skill_result(self,r): self.refresh_skills(); self.put(self.skillout,json.dumps(r,ensure_ascii=False,indent=2))
    def create_skill(self):
        q=self.query.get().strip() or simpledialog.askstring('NanoForge','مهارت موردنظر را توضیح دهید:',parent=self.root)
        if q: self.task({'op':'create_skill','text':q},self.skill_result)
    def import_skill(self):
        p=filedialog.askopenfilename(parent=self.root,filetypes=[('Skill packages','*.json *.zip *.md'),('All','*')])
        if p: self.task({'op':'import_skill','path':p},self.skill_result)
    def change_skill(self,op):
        k=self.selected_skill()
        if not k: return
        if op=='remove_skill' and not messagebox.askyesno('Remove','این نسخه حذف شود؟'): return
        if op=='activate_skill' and not messagebox.askyesno('Activate','محتوای اسکیل را بررسی کرده‌اید؟ فقط ابزارهای مجاز اجرا می‌شوند.'): return
        self.task({'op':op,'id':k},self.skill_result)
    def run_skill(self):
        k=self.selected_skill()
        if not k: return
        p=simpledialog.askstring('Skill parameters','پارامترهای JSON (مثلاً {"path":"data.csv"}) یا {}:',initialvalue='{}',parent=self.root)
        if p is not None: self.chat_command('/run '+k+' '+p)
    def discover(self):
        q=self.query.get().strip()
        if q and messagebox.askyesno('GitHub','فقط عبارت جستجو به GitHub ارسال شود؟ از اطلاعات خصوصی استفاده نکنید.'): self.task({'op':'discover','query':q},lambda r:self.put(self.skillout,json.dumps(r,ensure_ascii=False,indent=2)))
    def download(self):
        u=simpledialog.askstring('Package URL','آدرس HTTPS مستقیم بسته معتبر GitHub:',parent=self.root)
        if not u: return
        sha=simpledialog.askstring('SHA-256','هش مستقل و مورد اعتماد ۶۴ رقمی:',parent=self.root)
        if sha and messagebox.askyesno('Download','بسته فقط به صورت اسکیل داده‌ای وارد و در حالت پیش‌نویس می‌ماند. ادامه؟'): self.task({'op':'download','url':u,'sha':sha},self.skill_result)
    def paste_capture(self):
        try: text=self.root.clipboard_get()
        except tk.TclError: return messagebox.showinfo('Clipboard','ابتدا متن موردنظر را کپی کنید.')
        if not messagebox.askyesno('Capture','متن Clipboard در حافظه محلی ذخیره شود؟ اطلاعات حساس را بررسی کنید.'): return
        self.task({'op':'capture','text':text[:40000],'title':'Clipboard'},lambda r:self.attach_capture(text))
    def toggle_float(self):
        if self.floatwin and self.floatwin.winfo_exists(): self.floatwin.destroy(); self.floatwin=None; return
        w=self.floatwin=tk.Toplevel(self.root); w.overrideredirect(True); w.attributes('-topmost',True); w.configure(bg=BLUE); w.geometry('64x64+'+str(max(0,w.winfo_screenwidth()-90))+'+140'); b=tk.Label(w,text='NANO',bg=BLUE,fg='white',font=('Segoe UI',10,'bold'),cursor='hand2'); b.pack(fill='both',expand=True)
        b.bind('<Enter>',lambda e:self.expand_float()); b.bind('<Button-1>',lambda e:self.expand_float())
    def expand_float(self):
        w=self.floatwin
        if not w or not w.winfo_exists() or len(w.winfo_children())>1: return
        self.capture_target=foreground(); w.geometry('300x210+'+str(max(0,w.winfo_screenwidth()-320))+'+140');
        for label,fn in [('خواندن متن کپی‌شده',self.paste_capture),('خواندن پنجره فعال (Windows)',self.read_target),('باز کردن گفتگو',self.show_main),('جمع کردن',self.collapse_float),('بستن',self.toggle_float)]: ttk.Button(w,text=label,command=fn).pack(fill='x',padx=4,pady=1)
        w.winfo_children()[0].config(height=1)
    def collapse_float(self):
        w=self.floatwin
        for child in w.winfo_children()[1:]: child.destroy()
        w.geometry('64x64+'+str(max(0,w.winfo_screenwidth()-90))+'+140')
    def read_target(self):
        hwnd,title=self.capture_target
        if not hwnd: return messagebox.showinfo('Window','فقط در Windows و برای پنجره قابل دسترسی.')
        if messagebox.askyesno('Window capture','محتوای قابل دسترسی پنجره «'+title[:100]+'» خوانده و در حافظه ذخیره شود؟'): self.task({'op':'uian','hwnd':hwnd},lambda r:self.attach_capture(r))
    def attach_capture(self,text):
        self.show_main(); self.input.insert('end','\n\nمحتوای انتخاب‌شده (داده):\n'+text[:8000]+('\n[متن پیوست محدود شد؛ متن کامل‌تر در حافظه]' if len(text)>8000 else '')); self.input.focus_set()
    def show_main(self): self.root.deiconify(); self.root.lift(); self.nb.select(self.chat_page); self.input.focus_set()
    def open_dir(self,p):
        if os.name=='nt': os.startfile(str(p))
        else: messagebox.showinfo('Path',str(p))
    def close(self):
        if self.busy: self.cancel.set(); self.root.after(250,self.close); return
        self.store.close(); self.root.destroy()
    def run(self): self.root.mainloop()
