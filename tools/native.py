"""Drive the installed GalTransl Desktop backend on its loopback interface."""
import base64, contextlib, os, subprocess, tempfile, time, urllib.request, urllib.error
from prepare import *
SET=load(ROOT/'settings.json')
def http(url,data=None):
    body=None if data is None else json.dumps(data).encode()
    req=urllib.request.Request(url,data=body,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=25) as res:return json.load(res)
@contextlib.contextmanager
def service():
    distro=Path(SET['gal_root']);exe=distro/'backend/galtransl_backend.exe'
    with tempfile.TemporaryDirectory() as tmp:
        ready=Path(tmp)/'ready.json'
        with (ROOT/'reports/backend.log').open('ab') as out:
            p=subprocess.Popen([str(exe),'--host','127.0.0.1','--port','0','--ready-file',str(ready)],cwd=distro,stdout=out,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                for _ in range(180):
                    if ready.exists():break
                    if p.poll() is not None:raise RuntimeError('GalTransl exited before ready')
                    time.sleep(.25)
                port=load(ready)['port'];yield 'http://127.0.0.1:'+str(port)
            finally:
                p.terminate();p.wait(timeout=20)
def job(server,project,engine,stop=None):
    response=http(server+'/api/jobs',dict(project_dir=str(project),translator=engine,config_file_name='config.yaml'))
    jid=response['job_id']
    stop_sent=False
    while True:
        state=http(server+'/api/jobs/'+jid)
        status=state.get('status')
        if status in ('done','completed','failed','stopped','awaiting_input','error','success'):break
        if stop is not None and stop.is_set() and not stop_sent:
            token=base64.urlsafe_b64encode(str(project).encode()).decode().rstrip('=')
            try:http(server+'/api/projects/'+token+'/stop',{})
            except urllib.error.HTTPError as exc:
                if exc.code!=409:raise
            stop_sent=True
        if status is None:raise ValueError(str(state)[:500])
        time.sleep(.4)
    if status not in ('done','completed','success'):raise RuntimeError(str(state)[:1200])
    return {'id':jid,'status':status,'translator':engine}

