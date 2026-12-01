"""Local-only accounting, budget projections, and blinded pilot comparison."""
import contextlib
import json
import math
import re
import sqlite3
from jobs import ROOT, SET, STYLE, load, put, readtsv, selected, sha, tsv

def stage_rows(name):
    entries={}
    path=ROOT/'results'/name
    path.mkdir(parents=True,exist_ok=True)
    for fp in sorted(path.glob('*.tsv')):
        for row in readtsv(fp):
            old=entries.get(row['id'])
            if old and old['zh']!=row['zh']:raise ValueError('Conflicting result for '+row['id'])
            entries[row['id']]=row
    return entries

def comparison():
    first=stage_rows('baseline');second=stage_rows('draft');polished=stage_rows('polished')
    gold=readtsv(ROOT/'pilot/bilingual.tsv')
    key={};review=[];flags=[];complete=0
    controls=re.compile(r'%(?:[0-9$+.\-]*[diufxs]|%)|\\[nrt]')
    for r in gold:
        i=r['id'];baseline=first.get(i,{});layered=second.get(i,{})
        ab=('baseline','layered') if int(sha(i.encode())[:2],16)%2 else ('layered','baseline')
        key[i]=ab
        texts=dict(baseline=baseline.get('zh',''),layered=layered.get('zh',''))
        complete+=bool(all(texts.values()))
        review.append((i,r['stratum'],r['name'],r['ja'],r['zh'],texts[ab[0]],texts[ab[1]],polished.get(i,{}).get('zh','')))
        for name,row in [('baseline',baseline),('layered',layered),('polished',polished.get(i,{})),('locked',r if r['zh'] else {})]:
            if not row:continue
            ja=r['ja'];zh=row['zh'];msg=[]
            if sorted(controls.findall(ja))!=sorted(controls.findall(zh)):msg.append('格式标记不一致')
            if 'こるり' in ja and 'こるり' not in zh:msg.append('こるり暂定译名，请核对')
            if r['kind']=='name' and (zh.startswith('【')!=ja.startswith('【')):msg.append('人名单独出现时的括号')
            if row.get('warnings'):msg.append(row['warnings'])
            if msg:flags.append((i,name,ja,zh,' / '.join(msg)))
    tsv(ROOT/'pilot/ab-review.tsv',['id','stratum','speaker','ja','locked_reference','A','B','polished'],review)
    tsv(ROOT/'reports/quality-flags.tsv',['id','variant','ja','zh','review'],flags)
    put(ROOT/'reports/ab-key.json',key)
    judgements=ROOT/'pilot/judgments.tsv'
    if not judgements.exists():tsv(judgements,['id','preferred_A_B_tie','meaning','role_voice','terminology','rhythm','comment'],[])
    return dict(complete_pairs=complete,locked_in_pilot=sum(bool(r['zh']) for r in gold),flags=len(flags))

def estimate(groups,variant,phase,fixed):
    n=sum(map(len,groups.values()));batchsize=SET['batch_size']
    lo_in=hi_in=lo_out=hi_out=batches=0
    model=SET['draft_model' if phase=='draft' else 'polish_model']
    price=SET['models'][model]
    for block,rows in groups.items():
        guide=len(STYLE)
        if variant=='layered':
            fingerprint=sha(json.dumps([(r['id'],r['ja']) for r in rows],ensure_ascii=False).encode())[:12]
            path=ROOT/'gal/layered/draft'/f'{block:04d}-{fingerprint}'/'translation_guideline.md'
            guide=len(path.read_text(encoding='utf8'))
        if phase=='polish':
            guide+=sum(len(r['ja'])+8 for r in rows)
        for start in range(0,len(rows),batchsize):
            chunk=rows[start:start+batchsize];k=len(chunk);jp=sum(len(r['ja']) for r in chunk)
            chars=fixed+guide+jp+42*k
            lo_in+=math.ceil(chars*.60)
            hi_in+=math.ceil((chars+(6000 if start else 0))*1.25)
            lo_out+=min(SET['output_cap'],math.ceil(jp*.7+k*12))
            hi_out+=min(SET['output_cap'],math.ceil(jp*1.35+k*95))
            batches+=1
    def cost(inp,out):return round((inp*price['miss']+out*price['out'])/1e6,4)
    return dict(records=n,blocks=len(groups),batches=batches,variant=variant,phase=phase,model=model,
                input_tokens=[lo_in,hi_in],output_tokens=[lo_out,hi_out],peak_usd=[cost(lo_in,lo_out),cost(hi_in,hi_out)])

def main():
    records=load(ROOT/'data/records.json');fixture=load(ROOT/'reports/offline-transport.json')
    base=next(c['input_chars'] for c in fixture['loopback_requests'] if not c['layered'])
    fixture_ids={'0064:0C7C','0064:0C90','0064:0CD8'}
    fixed=base-len(STYLE)-sum(len(r['ja'])+42 for r in records if r['id'] in fixture_ids)
    scopes={s:selected(records,s) for s in ('pilot','full')}
    forecasts={}
    for scope,groups in scopes.items():
        forecasts[scope]={k:estimate(groups,v,p,fixed) for k,v,p in [('layered_draft','layered','draft'),('layered_polish','layered','polish'),('baseline_draft','baseline','draft')]}
    eligible={r['id'] for rows in scopes['full'].values() for r in rows}
    held=[(r['id'],r['kind'],r['ja']) for r in records if not r['zh'] and r['id'] not in eligible]
    tsv(ROOT/'reports/held.tsv',['id','kind','ja'],held)
    calls=[];db=ROOT/'reports/usage.sqlite'
    if db.exists():
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
            c.row_factory=sqlite3.Row
            calls=[dict(row) for row in c.execute('select * from calls order by id')]
    columns=['id','utc','stage','model','status','hit','miss','output','peak_micro','hold_micro']
    tsv(ROOT/'reports/usage.tsv',columns,([r[k] for k in columns] for r in calls))
    actual={k:sum(r[k] or 0 for r in calls) for k in ('hit','miss','output','peak_micro','hold_micro')}
    actual.update(reservations=len(calls),unknown=sum(r['status']=='reserved' for r in calls))
    ab=comparison()
    extrapolated={}
    for variant,phase,k,bucket in [('baseline','draft','baseline_draft','baseline'),('layered','draft','layered_draft','draft'),('layered','polish','layered_polish','polished')]:
        group=[r for r in calls if r['stage']=='/'.join(('pilot',variant,phase))]
        completed=stage_rows(bucket)
        required=[r['id'] for seq in scopes['pilot'].values() for r in seq]
        if not group or not required or not all(i in completed for i in required) or any(r['status']=='reserved' for r in group):continue
        factor=forecasts['full'][k]['batches']/forecasts['pilot'][k]['batches']
        extrapolated[k]=dict(pilot_actual_tokens=sum(r['hit']+r['miss']+r['output'] for r in group),pilot_peak_usd=sum(r['peak_micro'] for r in group)/1e6,full_batches_scale=factor,full_peak_usd=round(sum(r['peak_micro'] for r in group)*factor/1e6,3))
    deltas=[load(f) for f in sorted((ROOT/'reports/balance').glob('*.json'))]
    put(ROOT/'reports/costs.json',dict(actual=actual,forecast=forecasts,after_pilot_projection=extrapolated,account_deltas=deltas,held=len(held),quality=ab,fixture_protocol_chars=fixed,pricing_date=SET['pricing_date']))
    lines=['# 费用与用量','',f"账本记录 {len(calls)} 次请求预留，其中 {actual['unknown']} 次尚未取得 usage。已回报命中输入 {actual['hit']:,}、未命中输入 {actual['miss']:,}、输出 {actual['output']:,} token。由实际用量按峰价计算 USD {actual['peak_micro']/1e6:.6f}。"]
    if not calls:lines+=['','本工程至今实际翻译 API 费用为 **$0.00**。本地回放无需模型推理。']
    for v in deltas:lines+=['',v['stage']+' 的账户余额差额 '+str(v['account_delta'])+'。同账户同时使用、赠额或充值也会改变余额。']
    for name,row in extrapolated.items():lines+=['',f"{name} 已完成。以该组真实 usage 和全量批次数外推，峰价 USD {row['full_peak_usd']:.2f}。"]
    lines+=['','| 范围 | 处理 | 待处理条数 | 预计批次 | 输入 token 情景 | 输出 token 情景 | 峰价 USD 情景 |','|---|---|---:|---:|---:|---:|---:|']
    for scope,parts in forecasts.items():
        for k,q in parts.items():
            fmt=lambda a:'–'.join(f'{v:,.0f}' for v in a)
            amounts='–'.join(f'{v:.2f}' for v in q['peak_usd'])
            stage={'baseline_draft':'对照初译','layered_draft':'分层初译','layered_polish':'分层润色'}[k]
            lines.append(f"| {scope} | {stage} | {q['records']:,} | {q['batches']:,} | {fmt(q['input_tokens'])} | {fmt(q['output_tokens'])} | {amounts} |")
    for scope,keys,title in [('pilot',['baseline_draft','layered_draft'],'试译两组初译合计'),('full',['layered_draft','layered_polish'],'全候选文本分层初译与润色合计')]:
        sums=[sum(forecasts[scope][k]['peak_usd'][j] for k in keys) for j in (0,1)]
        lines+=['',f"**{title}**　USD {sums[0]:.2f}–{sums[1]:.2f}。"]
    lines+=['','以三行本地回放请求校准固定提示开销，另计每个项目的实际指南、原文与每条 42 个封装字符。低情景按每输入字符 0.60 token；高情景按 1.25 token，后续批次另加 6,000 字符历史。低、高情景的输出分别按原文字数 × 0.70 加每条 12 token、原文字数 × 1.35 加每条 95 token 估计。每次输出受项目设置的上限约束。润色每批携带该块初稿，以原文字数估算初稿长度。两情景均按峰时输入全未命中计价；重试、拆批、推理和人工增补均可能使实际用量超出情景。试译后应以 usage.tsv 和平台账单重新外推。','','全量已包含试译的分层初译，采用该版可复用场景缓存；试译中的对照版额外计费。费用情景未扣平台缓存折扣、低谷优惠和赠额。逐次预留与 token 见 usage.tsv。峰价核算与服务商账单分别记录。','','价格核验 '+SET['pricing_date']+'。[DeepSeek 定价](https://api-docs.deepseek.com/quick_start/pricing/) · [并发限制](https://api-docs.deepseek.com/quick_start/rate_limit/)']
    (ROOT/'reports/costs.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    progress=ROOT/'PROGRESS.md'
    marker='<!-- generated-report -->'
    history=progress.read_text(encoding='utf8').partition(marker)[0].rstrip()
    rows=len(readtsv(ROOT/'results/current.tsv'))
    snapshot=f"交付底稿 {rows:,} 条；试译盲评已成对 {ab['complete_pairs']} 条；用途暂缓 {len(held):,} 条。账本有 {len(calls)} 次预留，{actual['unknown']} 次待核。已回报输入 {actual['hit']+actual['miss']:,} token、输出 {actual['output']:,} token。详见 [费用报告](reports/costs.md)。"
    progress.write_text(history+'\n\n'+marker+'\n\n## 最近一次离线汇总\n\n'+snapshot+'\n',encoding='utf8')
    print('forecast and QA',actual,ab,'held',len(held))

if __name__=='__main__':main()
