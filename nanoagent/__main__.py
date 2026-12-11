import sys,json

def main():
    if '--worker' in sys.argv:
        # Wait for parent request: on Windows it assigns the Job Object before releasing input.
        try:
            raw=sys.stdin.buffer.read(1024*1024+1)
            if len(raw)>1024*1024: raise ValueError('Request too large')
            data=json.loads(raw.decode('utf-8'))
            from .resources import worker_limits
            worker_limits(data['config'])
            from .agent import dispatch
            result=dispatch(data['root'],data['config'],data['request'])
            sys.stdout.buffer.write(json.dumps({'ok':True,'result':result},ensure_ascii=False).encode('utf-8'))
        except BaseException as e:
            sys.stdout.buffer.write(json.dumps({'ok':False,'error':str(e)},ensure_ascii=False).encode('utf-8'))
        return
    if '--self-test' in sys.argv:
        import tempfile
        from pathlib import Path
        from .store import Store
        from .resources import DEFAULTS, launch_worker
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); st=Store(root); chat=st.chat(); st.close()
            r=launch_worker(root,{'op':'chat','chat':chat,'text':'/calc 6*7'},dict(DEFAULTS,ram_mb=512,timeout=60,adaptive=False))
            print(json.dumps(r,ensure_ascii=True)); return 0 if r.get('ok') and r.get('result')=='42' else 1
    from .gui import App
    App().run()
if __name__=='__main__': sys.exit(main())
