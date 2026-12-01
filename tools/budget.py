"""Small loopback adapter for cost reservations; GalTransl handles requests, caching and retries."""
import contextlib, datetime, decimal, http.server, math, os, secrets, sqlite3, threading, urllib.error, urllib.request
from native import SET,ROOT,json,load,put
D=decimal.Decimal
DB=ROOT/'reports/usage.sqlite'
class NeverRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def balance(secret):
    req=urllib.request.Request('https://api.deepseek.com/user/balance',headers={'Authorization':'Bearer '+secret})
    try:
        with urllib.request.build_opener(NeverRedirect()).open(req,timeout=8) as res:
            return {r['currency']:D(r['total_balance']) for r in json.load(res)['balance_infos']}
    except (OSError,ValueError,KeyError,decimal.InvalidOperation):
        return {}
def micro(tokens,price):return int((D(tokens)*D(str(price))).to_integral_value(rounding=decimal.ROUND_CEILING))
def conn():
    c=sqlite3.connect(DB,timeout=30)
    c.execute('create table if not exists calls(id integer primary key,utc text,stage text,model text,hold_micro integer,hit integer,miss integer,output integer,peak_micro integer,status text)')
    return c
def reserve(model,stage,cap,prices):
    worst=micro(prices['context_bound'],prices['miss'])+micro(SET['output_cap'],prices['out'])
    with contextlib.closing(conn()) as c, c:
        c.execute('begin immediate')
        prior=c.execute('select coalesce(sum(hold_micro),0) from calls').fetchone()[0]
        if prior+worst>cap:raise ValueError('Budget exhausted or insufficient for the worst-case request reservation')
        return c.execute('insert into calls(utc,stage,model,hold_micro,status) values(?,?,?,?,?)',(datetime.datetime.now(datetime.timezone.utc).isoformat(),stage,model,worst,'reserved')).lastrowid
def settle(ident,usage,prices):
    prompted=int(usage['prompt_tokens']);generated=int(usage['completion_tokens'])
    hit=int(usage.get('prompt_cache_hit_tokens',usage.get('prompt_tokens_details',{}).get('cached_tokens',0)))
    if not 0<=hit<=prompted<=prices['context_bound'] or not 0<=generated<=SET['output_cap']:raise ValueError('Unexpected usage, retain full reservation')
    cost=micro(hit,prices['hit'])+micro(prompted-hit,prices['miss'])+micro(generated,prices['out'])
    with contextlib.closing(conn()) as c,c:
        c.execute('update calls set hold_micro=?,peak_micro=?,hit=?,miss=?,output=?,status=? where id=?',(cost,cost,hit,prompted-hit,generated,'usage_reported',ident))
@contextlib.contextmanager
def gateway(model,stage,cap):
    secret=os.environ.get('RURI_API_KEY') or os.environ.get('DEEPSEEK_API_KEY')
    keyfile=ROOT/'secrets.local.json'
    if not secret and keyfile.is_file():secret=load(keyfile).get('api_key')
    if not secret:raise ValueError('Missing RURI_API_KEY or secrets.local.json')
    endpoint=SET['endpoint']
    if not endpoint.startswith('https://'):raise ValueError('Use an HTTPS provider endpoint')
    prices=SET['models'][model];auth=secrets.token_urlsafe(22)
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            if self.path!='/v1/chat/completions' or not secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+auth):
                self.send_error(403);return
            try:
                length=int(self.headers['Content-Length'])
                if not 0<length<1000000:raise ValueError('Unsupported request size')
                payload=json.loads(self.rfile.read(length))
                if payload.get('model')!=model or payload.get('stream') or payload.get('n',1)!=1 or payload.get('tools'):raise ValueError('Unsupported request shape')
                payload.pop('stream_options',None);payload.pop('max_completion_tokens',None);payload['max_tokens']=SET['output_cap']
                ident=reserve(model,stage,cap,prices)
            except (ValueError,KeyError,TypeError) as exc:self.send_error(403,str(exc));return
            try:
                req=urllib.request.Request(endpoint,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+secret})
                with urllib.request.build_opener(NeverRedirect()).open(req,timeout=240) as res:data=res.read()
                settle(ident,json.loads(data)['usage'],prices)
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            except Exception:
                # The provider might have billed the request; keep its reservation on uncertainty.
                self.send_error(502,'No verified usage or upstream response; see usage.sqlite')
    reconcile=SET.get('record_balance_delta',False) and urllib.parse.urlsplit(endpoint).hostname=='api.deepseek.com'
    before=balance(secret) if reconcile else {}
    srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
    srv.daemon_threads=False
    th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
    try:yield ('http://127.0.0.1:'+str(srv.server_port)+'/v1/chat/completions',auth)
    finally:
        srv.shutdown();srv.server_close();th.join()
        if before:
            after=balance(secret)
            now=datetime.datetime.now(datetime.timezone.utc)
            put(ROOT/'reports/balance'/(now.strftime('%Y%m%dT%H%M%S%fZ')+'.json'),dict(utc=now.isoformat(),stage=stage,account_delta={k:str(before[k]-after[k]) for k in before.keys() & after.keys()}))

