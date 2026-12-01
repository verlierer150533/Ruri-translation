"""Optional evidence-linked scene notes for GalTransl's translation_guideline.md."""
import argparse
import json
import urllib.request
from decimal import Decimal
from jobs import ROOT, SET, load, put, sha, data, exclusive
from budget import gateway

PROMPT="""读这一个游戏剧本块的日文摘录。分支可能互斥。为中文译者列出最多五条可复核的简短说明。
每条写 kind（事件、称谓、关系、意象、分歧之一）、text（中文概括）、evidence（含 id 与日文逐字短引 quote 的数组）。
覆盖行动主体、称谓和事件变化；道具重现与伏笔需区分。没有明文支持的因果或路线归属不作推断。
不得从译文风格样本补写剧情。返回 JSON 对象 {"notes":[...]}；菜单或证据不足可给空数组。"""
def batches(rows):
    parts=[];chunk=[];size=0
    for row in rows:
        length=len(row['ja'])+len(row['name'])+30
        if size+length>13000 and chunk:parts.append(chunk);chunk=[];size=0
        chunk.append(row);size+=length
    if chunk:parts.append(chunk)
    return parts

def plan(scope):
    records,scenes,_=data()
    sample=set(load(ROOT/'pilot/ids.json'));groups={}
    for r in records:
        if scope=='pilot' and r['id'] not in sample:continue
        if r['kind'] in ('label_candidate','name','unresolved'):continue
        groups.setdefault(r['block'],[]).append(r)
    requests=[]
    for b,group in groups.items():
        for rows in batches(group):
            body=json.dumps({'title':scenes[b]['label'],'lines':[[r['id'],r['name'],r['ja']] for r in rows]},ensure_ascii=False,separators=(',',':'))
            digest=sha((PROMPT+body).encode())[:20]
            requests.append((b,rows,body,ROOT/'context/notes-cache'/f'{b:04d}-{digest}.json'))
    return requests

def validated(raw,rows):
    mapping={r['id']:r['ja'] for r in rows}
    notes=raw['notes']
    if not isinstance(notes,list) or len(notes)>5:raise ValueError('Invalid number of notes')
    for note in notes:
        if note['kind'] not in ('事件','称谓','关系','意象','分歧') or not isinstance(note['text'],str) or not note['text'].strip() or len(note['text'])>400:raise ValueError('Invalid note')
        evidence=note['evidence']
        if not isinstance(evidence,list) or not 1<=len(evidence)<=8:raise ValueError('Missing or excessive citations')
        for e in evidence:
            if not e['quote'].strip() or e['quote'] not in mapping[e['id']]:raise ValueError('Quotation does not match source '+e['id'])
    return notes

def index(requests):
    result={}
    for block,rows,body,path in requests:
        if path.exists():
            notes=validated(load(path),rows)
            result.setdefault(str(block),[]).extend(notes)
    return result

def execute(args):
    reqs=plan(args.scope);remaining=[q for q in reqs if not q[3].exists()]
    model=SET.get('context_model',SET['draft_model'])
    price=SET['models'][model]
    chars=sum(len(PROMPT)+len(q[2]) for q in remaining)
    scenarios=[round((chars*f*price['miss']+len(remaining)*out*price['out'])/1e6,3) for f,out in [(0.6,350),(1.25,1400)]]
    info=dict(scope=args.scope,model=model,batches=len(reqs),pending=len(remaining),prompt_characters=chars,peak_usd_scenario=scenarios)
    put(ROOT/'reports'/('context-plan-'+args.scope+'.json'),info)
    print(info)
    if args.run and remaining:
        with gateway(model,args.scope+'/context/notes',int(args.budget_usd*1000000)) as (address,token):
            for b,rows,body,path in remaining:
                payload=dict(model=model,messages=[dict(role='system',content=PROMPT),dict(role='user',content=body)],response_format={'type':'json_object'},stream=False)
                req=urllib.request.Request(address,data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
                with urllib.request.urlopen(req,timeout=270) as res:answer=json.load(res)
                notes=validated(json.loads(answer['choices'][0]['message']['content']),rows)
                put(path,dict(block=b,model=model,notes=notes))
    full=reqs if args.scope=='full' else plan('full')
    put(ROOT/'context/generated-notes.json',index(full))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--scope',choices=['pilot','full'],default='pilot')
    parser.add_argument('--run',action='store_true')
    parser.add_argument('--authorize-paid',action='store_true')
    parser.add_argument('--budget-usd',type=Decimal,default=Decimal(0))
    args=parser.parse_args()
    if args.run and (not args.authorize_paid or args.budget_usd<=0):parser.error('Paid notes require a positive authorized total budget')
    with exclusive():execute(args)

