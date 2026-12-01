"""Rebuild stable source IDs, typed AIL string references, context and native input."""
import csv, hashlib, json, re, struct, unicodedata
from collections import Counter, defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
O=ROOT/'original'
D=O/'extracted'
def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def put(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=1)+'\n',encoding='utf8')
    tmp.replace(p)
def tsv(p,cols,rows):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter='\t');w.writerow(cols);w.writerows(rows)
    tmp.replace(p)
def readtsv(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f,delimiter='\t'))
def key(s,o):return f'{s:04d}:{o:04X}'
def sha(b):return hashlib.sha256(b).hexdigest()
def unpack(data,n):
    frame=bytearray(b' '*4078+b'\0'*18);w=4078;i=0;ctl=0;out=bytearray()
    while len(out)<n:
        ctl>>=1
        if not ctl&256:ctl=data[i]|0xff00;i+=1
        if ctl&1:
            a,z=data[i:i+2];i+=2;a|=(z&240)<<4
            for j in range(min((z&15)+3,n-len(out))):
                v=frame[(a+j)&4095];out.append(v);frame[w]=v;w=(w+1)&4095
        else:
            v=data[i];i+=1;out.append(v);frame[w]=v;w=(w+1)&4095
    return bytes(out)
def refs(code,start,offsets):
    # Operands are byte-indexed, with a BE pool displacement. Accept only true entry starts.
    hits={}
    for m in re.finditer(rb'(?=(\x00[\x00\x01]\xff(.)(..)))',code,re.S):
        addr=m.start();rel=int.from_bytes(m[3],'big')
        if rel in offsets and m[2][0]<32:hits[addr]=(m[2][0],offsets[rel])
    groups=[]
    for addr,(idx,record) in hits.items():
        if idx!=0:continue
        group=[record]; j=addr+6
        while j in hits and hits[j][0]==len(group):
            group.append(hits[j][1]);j+=6
        groups.append({'pc':addr+start,'rows':group,'following':code[j:j+4].hex()})
    return groups
SAMPLE={11:'系统时间菜单',14:'地图选项',64:'开场独居与男主独白',78:'喜剧对峙',83:'结局的沉默与依恋',99:'同一约会的迟到分支',166:'三人谈话与道具线索',243:'抒情与喜剧切换',354:'重逢与纸飞机意象',485:'结局称谓',510:'分手场景与旁观者',554:'多人物日常约定',715:'标题呼应与结局'}
SUM={64:'博士搬进新租的公寓。独居的期待与不安被阳子的插话打断，搬家谈话涉及房间闹鬼的传言。',65:'阳子抱怨搬箱子，和博士拌嘴。与前段一起校对搬家当天的称呼和笑点。',66:'宴席结束后，寿与博士的睡声引出下一段。',78:'博士回家，想到こるり出现后家里失去安宁，独白带夸张的自怜。',83:'博士与こるり沉默地回家。他抱住哭泣的她，末句转到窗外的雪。',99:'同一约会有迟到五分钟与三十分钟等场景标记，不应拼成连续独白。',166:'綾霞在神社附近找瑠璃。她取出装着精灵石的护身袋，向瑠璃递过去。',243:'博士用自问起笔，结尾把世界转动与自己头晕并置。',354:'博士在风中半梦半醒。重逢场景结尾，白色纸飞机从两人头顶飞过。',485:'双葉称呼「真部さ～ん」。称姓与拖长音都参与这段结局的口吻。',510:'博士旁观美弥和沢田的离别。结束时美弥独自站在店里，他没有上前搭话。',554:'考试复习的约定。放学铃、博士的感叹和瑠璃的发言分属不同声部。',715:'季节已到夏天，瑠璃说「ただいまあ」。末尾以「ふりむけば隣に」呼应标题。',11:'调整游戏时间的菜单，包含前进、后退、确定和取消。',14:'地图提供住宅、学校、神社等目的地。按钮文字保持简短。'}
def prepare():
    src=load(D/'source.json');manifest=load(D/'manifest.json')
    tab=readtsv(D/'source.tsv')
    assert [(int(x['script_id']),int(x['offset_hex'],16),x['source']) for x in tab]==[(r['script_id'],r['offset'],r['text']) for r in src]
    arch=(O/'SALL.SNL').read_bytes()
    count=struct.unpack_from('<I',arch)[0];sizes=struct.unpack_from(f'<{count}I',arch,4)
    pos=4+count*4; packed={}
    for s,n in enumerate(sizes):
        if n not in (0,0xffffffff):packed[s]=arch[pos:pos+n];pos+=n
    assert pos==len(arch) and len(packed)==len(manifest)
    gold={}
    for r in readtsv(next(O.glob('*0066_zh.tsv'))):
        rid=key(int(r['script_id']),int(r['offset_hex'],16))
        assert rid not in gold and r['zh'];gold[rid]=(r['source'],r['zh'])
    by=defaultdict(list)
    for r in src:by[r['script_id']].append(r)
    records=[]; allgroups=[];labels=[];scenes=[];names=defaultdict(list); signatures=Counter()
    choices={'話す','陽子について考える','寿について考える','やっぱりやめる'}
    for m in manifest:
        s=m['script_id'];data=(D/'scripts'/f'SALL_{s:04d}.bin').read_bytes()
        part=packed[s];flag,size=struct.unpack_from('<HI',part)
        assert flag in (0,1) and len(part)==m['packed_size'] and size==len(data)
        assert (unpack(part[6:],size) if flag else part[6:])==data
        _,ls,cs,ts=struct.unpack_from('<IHHI',data);start=12+ls;pool=start+cs
        assert pool==m['text_offset'] and pool+ts==len(data) and ts==m['text_size']
        raw={pool+x.start():x.group().decode('cp932') for x in re.finditer(rb'[^\0]+',data[pool:])}
        assert raw=={r['offset']:r['text'] for r in by[s]}
        code=data[start:pool];ly=list(struct.iter_unpack('<HH',data[12:start]));lt=defaultdict(list)
        for lab,off in ly:
            labels.append([s,lab,off,hex(start+off),0<=off<=cs]);lt[off].append(lab)
        ids={o-pool:key(s,o) for o in raw}
        groups=refs(code,start,ids); texts={key(s,o):t for o,t in raw.items()}
        meta=defaultdict(list)
        for g in groups:
            g.update(block=s,labels=lt.get(g['pc']-start,[]))
            gs=g['rows'];ss=[texts[k] for k in gs]
            who=ss[0][1:-1] if re.fullmatch('【[^】]+】',ss[0]) else ''
            g['speaker']=who;g['text']=''.join(ss[1:] if who else ss)
            for k in gs:meta[k].append((who,g['pc']))
            allgroups.append(g)
        option_refs={rid for g in groups if not g['speaker'] and len(g['rows'])>=2 and g['following'].startswith('1202') for rid in g['rows']}
        rows=[]
        for n,(off,t) in enumerate(raw.items()):
            rid=key(s,off); uses=meta[rid];sp={a for a,p in uses};speaker=next(iter(sp)) if len(sp)==1 else ''
            if re.fullmatch('【[^】]+】',t):kind='name'
            elif s in (11,14) or t in choices:kind='menu_or_choice'
            elif rid in option_refs and len(t)<36:kind='choice_candidate'
            elif t=='日付エラー' or '%' in t and '日付' in t:kind='system'
            elif not uses and (t.startswith(('ＯＰ・','ＥＤ・')) or n==0 and len(t)<=20 and not re.search('[。！？‥～「」]',t)):kind='label_candidate'
            elif speaker:kind='dialogue'
            elif uses and re.match(r'^(?:目の前にそびえ立つ|今日から、俺はこのマンション|とある事情で、今まで暮らしていた家|ここが、新たな俺の居場所|俺は感嘆の息|俺はその場を|と、その時)',t):kind='narration_candidate'
            elif uses:kind='display_unattributed'
            else:kind='unresolved'
            if rid in gold:assert gold[rid][0]==t
            row=dict(id=rid,block=s,order=n,offset=off,ja=t,kind=kind,name=speaker if kind=='dialogue' else '',references=[pc for _,pc in uses],zh=gold.get(rid,('',''))[1])
            rows.append(row);records.append(row)
            if kind=='name':names[t[1:-1]].append(rid)
        if rows:
            cast=sorted({r['ja'][1:-1] for r in rows if r['kind']=='name'})
            head=rows[0];label=head['ja'] if head['kind']=='label_candidate' else ''
            scene=dict(block=s,label=label,cast=cast,stage='结局标记' if label.startswith('ＥＤ・') else '序章标记' if label.startswith('ＯＰ・') else '待定',summary=SUM.get(s,''),evidence=[{'id':r['id'],'ja':r['ja']} for r in (rows[:3]+rows[-2:])],rows=len(rows),refs=len(groups))
            scenes.append(scene)
    assert len(gold)==sum(bool(r['zh']) for r in records)
    put(ROOT/'data/records.json',records);put(ROOT/'analysis/pages.json',allgroups);put(ROOT/'context/scenes.json',scenes)
    tsv(ROOT/'analysis/labels.tsv',['block','label','code_relative','file_offset','in_bounds'],labels)
    tsv(ROOT/'analysis/scene-index.tsv',['block','stage','label','cast','summary','rows','page_candidates'],[(s['block'],s['stage'],s['label'],' / '.join(s['cast']),s['summary'],s['rows'],s['refs']) for s in scenes])
    tsv(ROOT/'context/name-index.tsv',['ja','occurrences','first_id','last_id'],[(name,len(ids),ids[0],ids[-1]) for name,ids in sorted(names.items())])
    cols=['id','block','order','offset','kind','name','ja','zh']
    tsv(ROOT/'data/bilingual.tsv',cols,([r[k] for k in cols] for r in records))
    sample=[r for r in records if r['block'] in SAMPLE];put(ROOT/'pilot/ids.json',[r['id'] for r in sample])
    tsv(ROOT/'pilot/bilingual.tsv',cols+['stratum'],([r[k] for k in cols]+[SAMPLE[r['block']]] for r in sample))
    for s,rows in by.items():
        natives=[{'id':r['id'],'message':r['ja'],**({'name':r['name']} if r['name'] else {})} for r in records if r['block']==s]
        put(ROOT/f'gal/master/gt_input/SALL_{s:04d}.json',natives)
    audit=dict(archive_sha256=sha(arch),slots=count,verified_payloads=len(packed),blocks_with_text=len(scenes),records=len(records),unique=len({r['ja'] for r in records}),chars=sum(len(r['ja']) for r in records),locked=len(gold),sample=len(sample),sample_locked=sum(bool(r['zh']) for r in sample),labels=len(labels),out_of_range_labels=sum(not a[-1] for a in labels),page_candidates=len(allgroups),referenced_strings=sum(bool(r['references']) for r in records),categories=dict(Counter(r['kind'] for r in records)),observed_hook_coverage='see reports/luna.json')
    put(ROOT/'reports/corpus.json',audit);print(audit)
if __name__=='__main__':prepare()
