"""Exercise native translation and cache resume using a loopback fixture with existing translations."""
import contextlib, http.server, json, re, tempfile, threading, time
from pathlib import Path
from jobs import data,make,service,job,cfg,SET,ROOT,load,put
import budget
def check_budget(tmp):
    old=budget.DB
    budget.DB=tmp/'budget.sqlite'
    try:
        price=SET['models'][SET['draft_model']]
        worst=budget.micro(price['context_bound'],price['miss'])+budget.micro(SET['output_cap'],price['out'])
        a=budget.reserve(SET['draft_model'],'offline',worst,price)
        try:budget.reserve(SET['draft_model'],'offline',worst,price)
        except ValueError:pass
        else:raise AssertionError('Duplicate reservation admitted')
        budget.settle(a,dict(prompt_tokens=400,prompt_cache_hit_tokens=200,completion_tokens=50),price)
        with contextlib.closing(budget.conn()) as c:
            actual=c.execute('select hold_micro from calls').fetchone()[0]
        assert 0<actual<worst
        return {'unsettled_reservation_denied':True,'usage_reconciled':True}
    finally:budget.DB=old
def main():
    a,sc,profiles=data()
    rows=[r for r in a if r['id'] in {'0064:0C7C','0064:0C90','0064:0CD8'}]
    assert len(rows)==3 and all(r['zh'] for r in rows)
    known={r['ja']:r['zh'] for r in rows};calls=[]
    class Fixture(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            b=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.path!='/v1/chat/completions':self.send_error(404);return
            prompt=b['messages'][-1]['content']; answers=[]
            payload_text='\n'.join(str(m['content']) for m in b['messages'])
            calls.append(dict(path=self.path,stream=b.get('stream',False),model=b['model'],layered='跨场景线索' in payload_text,polish='以下是本段待校对初稿' in payload_text and all(v in payload_text for v in known.values()),input_chars=sum(len(m['content']) for m in b['messages'])))
            for sig,raw in re.findall(r'(?m)^([a-zA-Z0-9]{3})\|(\{[^\r\n]+\})\s*$',prompt):
                obj=json.loads(raw)
                if obj.get('src') in known:
                    answers.append(sig+'|'+json.dumps({'id':obj['id'],'dst':known[obj['src']]},ensure_ascii=False))
            if len(answers)!=len(rows):self.send_error(400,'Fixture sources do not match');return
            pay={'id':'offline-fixture','created':int(time.time()),'model':b['model'],'object':'chat.completion','choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':'\n'.join(answers)}}],'usage':{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0}}
            raw=json.dumps(pay).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Fixture)
    bg=threading.Thread(target=server.serve_forever,daemon=True);bg.start()
    try:
        with tempfile.TemporaryDirectory(prefix='ruri-fixture-') as folder, service() as srv:
            root=Path(folder)
            for variant,phase in [('baseline','draft'),('layered','draft'),('layered','polish')]:
                p=root/variant/phase;before=len(calls);model=SET[phase+'_model']
                make(p,rows,sc[64],profiles,variant,model,phase,{r['id']:r for r in rows})
                cfg(p,model,(f'http://127.0.0.1:{server.server_port}/v1/chat/completions','local-fixture'))
                job(srv,p,'ForGal-json')
                first=len(calls);out=load(p/'gt_output/scene.json')
                assert first==before+1 and len(out)==len(rows) and all(q['id']==r['id'] and q['message']==r['zh'] and q['src_msg']==r['ja'] for q,r in zip(out,rows)), (first,out,calls)
                job(srv,p,'ForGal-json')
                assert len(calls)==first and calls[-1]['layered']==(variant=='layered') and calls[-1]['polish']==(phase=='polish') and not calls[-1]['stream']
            result={'native_model_path':'ForGal-json','fixture_records':len(rows),'loopback_requests':calls,'resume_extra_requests':0,'external_requests':0,'budget':check_budget(root)}
            put(ROOT/'reports/offline-transport.json',result);print(result)
    finally:server.shutdown();server.server_close();bg.join()
if __name__=='__main__':main()
