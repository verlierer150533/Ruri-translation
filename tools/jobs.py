"""Prepare and run bounded GalTransl scene jobs. All paid work requires an explicit scope and cap."""
import argparse, contextlib, math, os, re, runpy, tempfile, threading, msvcrt
from concurrent.futures import ThreadPoolExecutor, as_completed
import yaml
from prepare import *
from context import STYLE,TERMS
from native import SET,service,job
from budget import gateway, D as Decimal
IDLE=('http://127.0.0.1:1/v1/chat/completions','disabled-offline')
def cfg(target,model,endpoint=IDLE):
    c=yaml.safe_load((ROOT/'references/GalTransl-8.6.1-runtime.yaml').read_text(encoding='utf8'))
    c['backendSpecific']['OpenAI-Compatible'].update(tokens=[dict(token=endpoint[1],endpoint=endpoint[0],modelName=model,contextWindow=SET['models'][model]['context_bound'],stream=False)],checkAvailable=False,stream=False,maxApiRetries=2,apiTimeout=270,apiErrorWait=2)
    c['common'].update({'gpt.numPerRequestTranslate':SET['batch_size'],'workersPerProject':1,'splitFile':'no','save_steps':1,'gpt.contextNum':8,'gpt.multiTurn':True,'gpt.multiTurn.maxTurns':3,'gpt.multiTurn.maxChars':14000,'gpt.enhance_jailbreak':False,'gpt.enableProofRead':False,'retranslKey':[],'saveLog':False,'retranslFail':True})
    c['plugin'].update(filePlugin='file_galtransl_json',textPlugins=[],problemPlugins=['problem_common'],file_galtransl_json=dict(output_with_src=True))
    c['dictionary'].update({'preDict':[],'postDict':[],'gpt.dict':['(project_dir)glossary.txt']})
    if 'dictionary' not in yaml.safe_load((ROOT/'references/GalTransl-8.6.1-runtime.yaml').read_text(encoding='utf8')):raise ValueError('Template dictionary section changed')
    target.mkdir(parents=True,exist_ok=True)
    (target/'config.yaml').write_text(yaml.safe_dump(c,allow_unicode=True,sort_keys=False),encoding='utf8')
    dictionary={k:(v,'按人物与语境判定') for k,v in TERMS.items()}
    for term in readtsv(ROOT/'context/term-overrides.tsv'):
        if not term['ja'] or not term['zh']:raise ValueError('Both glossary forms are required')
        dictionary[term['ja']]=(term['zh'],term['note'])
    (target/'glossary.txt').write_text(''.join(f'{a}\t{b}\t{note}\n' for a,(b,note) in dictionary.items()),encoding='utf8')
def cache_seed(target,rows,filename='scene.json',merge=False):
    cp=target/'transl_cache'/filename
    sentence=runpy.run_path(str(ROOT/'references/GalTransl/GalTransl/CSentense.py'))['CSentense']
    native=[sentence(r['ja'],r['name'],i) for i,r in enumerate(rows,1)]
    for left,right in zip(native,native[1:]):
        left.next_tran=right;right.prev_tran=left
    seeded=[]
    for obj,r in zip(native,rows):
        obj.analyse_dialogue()
        if r['zh']:
            seeded.append(dict(index=obj.index,name=obj.speaker,pre_src=r['ja'],post_src=obj.post_src,pre_dst=r['zh'],trans_by='existing-reviewed',proofread_by=''))
    if merge and cp.exists():
        existing={entry['index']:entry for entry in load(cp)}
        for entry in seeded:existing.setdefault(entry['index'],entry)
        seeded=[existing[i] for i in sorted(existing)]
    put(cp,seeded)
def data():
    return load(ROOT/'data/records.json'),{s['block']:s for s in load(ROOT/'context/scenes.json')},load(ROOT/'context/characters.json')
def make(target,rows,sc,profiles,variant,model,phase,draft=None):
    inp=[dict(id=r['id'],message=r['ja'],**({'name':r['name']} if r['name'] else {})) for r in rows]
    identity=sha(json.dumps(inp,ensure_ascii=False).encode())
    before=target/'input.sha256'
    if before.exists() and before.read_text()!=identity:raise ValueError(f'Input changed: choose a new project folder: {target}')
    cfg(target,model);before.write_text(identity)
    put(target/'gt_input/scene.json',inp)
    guide=[STYLE]
    if variant=='layered':
        guide+=[(ROOT/'context/world.md').read_text(encoding='utf8'),
               '剧情阶段：'+sc['stage']+'。场景标题：'+sc['label']+'。尚待核实的路线归属不要补入译文。',
               sc.get('route_context','') or '未识别可归属的人物路线。',
               '当前场景：'+(sc['summary'] or '以以下原文锚点把握情境。')+'\n'+'\n'.join(i+' '+s for i,s in sc['anchor_quotes']),
               '场内直接标记的说话人示例（可能来自不同支线，不能把例句的事件移植到本场）：']
        for n in sc['cast'][:8]:
            if n not in profiles:continue
            ex=profiles[n]['examples']
            for group in ex.values():
                if group:guide.append(n+' / '+group[0][0]+' '+group[0][1][:85])
        guide+=['相邻句由 GalTransl 按当前块输入顺序带入。分支选项并列时不要串作同一次对话。']
        for field,title in [('incoming_candidates','转入候选'),('outgoing_candidates','转出候选')]:
            links=sc.get(field,[])[:4]
            if links:guide.append(title+'（仅供查线索）：'+'；'.join(f"{x['block']:04d} {x['title']}" for x in links))
        guide.append('已有定稿的文风参照：\n'+(ROOT/'context/approved-examples.txt').read_text(encoding='utf8'))
        notes=load(ROOT/'context/scene-notes.json').get(str(sc['block']),[])
        for note in notes:
            if not note.get('source_ids') or not note.get('text'):raise ValueError('Scene note needs evidence IDs and text')
            guide.append('复核补记 '+', '.join(note['source_ids'])+'：'+note['text'])
        generated=ROOT/'context/generated-notes.json'
        if generated.exists():
            registry=load(generated)
            for b in [sc['block']]+[v['block'] for v in sc.get('incoming_candidates',[])[:2]]:
                material=registry.get(str(b),[])[:5]
                for note in material:
                    refs=', '.join(e['id'] for e in note['evidence'])
                    origin='本场' if b==sc['block'] else '候选前场'
                    guide.append(f"{origin}资料（模型草案；{refs}）：{note['text']}")
    if phase=='polish':
        guide+=['以下是本段待校对初稿，按输入 id 对照原文逐句改进。输出最终译文，保留必要的歧义与口吻差异。']
        guide.extend(f'{i}. {draft[r["id"]]["zh"]}' for i,r in enumerate(rows,1))
    (target/'translation_guideline.md').write_text('\n\n'.join(guide),encoding='utf8')
    return target
def configure_master(a):
    master=ROOT/'gal/master'
    cfg(master,SET['draft_model'])
    (master/'translation_guideline.md').write_text(STYLE,encoding='utf8')
    for block in sorted({r['block'] for r in a if r['zh']}):
        cache_seed(master,[r for r in a if r['block']==block],f'SALL_{block:04}.json')
def selected(a,scope):
    allowed=set(load(ROOT/'pilot/ids.json'));groups=defaultdict(list)
    decisions={row['id']:row['decision'] for row in readtsv(ROOT/'context/review-decisions.tsv')}
    if set(decisions)-{r['id'] for r in a} or set(decisions.values())-{'include','exclude'}:raise ValueError('Invalid source review decision')
    for r in a:
        if scope=='pilot' and r['id'] not in allowed:continue
        if decisions.get(r['id'])=='exclude':continue
        if scope=='full' and r['kind'] in ('label_candidate','unresolved') and r['id'] not in allowed and decisions.get(r['id'])!='include':continue
        if r['zh']:continue
        groups[r['block']].append(r)
    return groups
def tasks(scope,variant,phase):
    a,sc,profiles=data();groups=selected(a,scope)
    drafts={}
    for f in (ROOT/'results/draft').glob('*.tsv'):
        for r in readtsv(f):
            old=drafts.get(r['id'])
            if old and old['zh']!=r['zh']:raise ValueError('Conflicting drafts for '+r['id'])
            drafts[r['id']]=r
    model=SET[('polish' if phase=='polish' else 'draft')+'_model'];jobs=[]
    for s,rows in groups.items():
        if phase=='polish' and any(r['id'] not in drafts for r in rows):continue
        fingerprint=sha(json.dumps([(r['id'],drafts[r['id']]['zh'] if phase=='polish' else r['ja']) for r in rows],ensure_ascii=False).encode())[:12]
        target=ROOT/'gal'/variant/phase/f'{s:04d}-{fingerprint}'
        make(target,rows,sc[s],profiles,variant,model,phase,drafts)
        jobs.append((target,rows))
    return jobs,model
def export(target,rows,variant,phase,known=None):
    output=load(target/'gt_output/scene.json')
    if len(output)!=len(rows):raise ValueError('Output length mismatch')
    result=[]
    cache=load(target/'transl_cache/scene.json'); cache_by={v['index']:v for v in cache}
    for i,(entry,row) in enumerate(zip(output,rows),1):
        if entry.get('id')!=row['id'] or entry.get('src_msg')!=row['ja'] or not entry.get('message'):raise ValueError(f'Output alignment failed: {row["id"]}')
        c=cache_by[i]
        if 'failed' in str(c.get('trans_by','')).lower() or '翻译失败' in str(c.get('problem','')):raise ValueError('Translation failures remain; resume the native job')
        prior=(known or {}).get(row['id'])
        result.append((row['id'],row['ja'],prior['zh'] if prior else entry['message'],c.get('problem','')))
    bucket=('polished' if phase=='polish' else 'draft') if variant=='layered' else 'baseline'
    tsv(ROOT/'results'/bucket/(target.name+'.tsv'),['id','ja','zh','warnings'],result)
def smoke():
    a,sc,profiles=data();gold={r['id']:r['zh'] for r in a if r['zh']}
    result={'jobs':[],'lines':0,'native_punctuation_changes':[],'paid_calls':0}
    with service() as srv:
        for s in sorted({r['block'] for r in a if r['zh']}):
            rows=[r for r in a if r['block']==s and r['zh']]
            p=ROOT/'gal/offline-validation'/f'{s:04d}'
            make(p,rows,sc[s],profiles,'layered',SET['draft_model'],'draft')
            cache_seed(p,rows)
            result['jobs'].append(job(srv,p,'rebuildr'))
            out=load(p/'gt_output/scene.json');assert len(out)==len(rows)
            for q,r in zip(out,rows):
                assert q['id']==r['id']
                if q['message']!=r['zh']:
                    if q['message'].strip('「『」』')!=r['zh']:raise ValueError(q)
                    result['native_punctuation_changes'].append(r['id'])
            result['lines']+=len(out)
    for r in readtsv(ROOT/'context/translation-review.tsv'):
        if r['id'] in gold:gold[r['id']]=r['zh']
    result['locked_delivery_matches']=sum(r['zh']==gold[r['id']] for r in readtsv(ROOT/'results/current.tsv') if r['id'] in gold)
    assert result['locked_delivery_matches']==len(gold)
    put(ROOT/'reports/native-smoke.json',result);print(result)
@contextlib.contextmanager
def exclusive():
    with (ROOT/'gal/runner.lock').open('a+b') as f:
        if not f.tell():f.write(b'0');f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:raise RuntimeError('Another prepare/run process is using this project.') from exc
        try:yield
        finally:
            f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','smoke','run'])
    parser.add_argument('--scope',choices=['pilot','full'],default='pilot')
    parser.add_argument('--variant',choices=['baseline','layered'],default='layered')
    parser.add_argument('--phase',choices=['draft','polish'],default='draft')
    parser.add_argument('--budget-usd',type=Decimal,default=Decimal('0'))
    parser.add_argument('--authorize-paid',action='store_true')
    args=parser.parse_args()
    if args.action=='smoke':smoke();return
    if args.variant=='baseline' and args.phase=='polish':parser.error('Baseline is the first-pass A/B control.')
    if args.action=='run' and (not args.authorize_paid or args.budget_usd<=0):parser.error('Explicit payment authorization and a positive total project cap are required')
    with exclusive():execute(args)
def execute(args):
    jobs,model=tasks(args.scope,args.variant,args.phase)
    print(len(jobs),'projects',sum(len(rows) for _,rows in jobs),'eligible records',model)
    if args.action=='prepare':return
    if not jobs:raise ValueError('No eligible rows; polish requires a completed draft')
    import report
    bucket=('polished' if args.phase=='polish' else 'draft') if args.variant=='layered' else 'baseline'
    known=report.stage_rows(bucket)
    remaining=[]
    for p,rows in jobs:
        prior=[r for r in rows if r['id'] in known]
        if any(known[r['id']]['ja']!=r['ja'] for r in prior):raise ValueError('Existing output has different Japanese at the same offset')
        if len(prior)==len(rows):continue
        if prior:cache_seed(p,[dict(r,zh=known.get(r['id'],{}).get('zh','')) for r in rows],merge=True)
        remaining.append((p,rows))
    if not remaining:
        import luna
        luna.main();report.main();return
    with gateway(model,'/'.join((args.scope,args.variant,args.phase)),int(args.budget_usd*1000000)) as gate, service() as server:
        stop=threading.Event()
        def work(pair):
            if stop.is_set():return
            p,rows=pair;cfg(p,model,gate)
            try:
                job(server,p,'ForGal-json',stop);export(p,rows,args.variant,args.phase,known)
            finally:cfg(p,model)
        with ThreadPoolExecutor(max_workers=int(SET['workers'])) as pool:
            futures=[pool.submit(work,pair) for pair in remaining]
            try:
                for task in as_completed(futures):task.result()
            except BaseException:
                stop.set()
                for task in futures:task.cancel()
                raise
    import luna
    luna.main()
    report.main()
if __name__=='__main__':main()
