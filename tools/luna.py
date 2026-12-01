"""Export deterministic exact-match data and replay real TextOutA history offline."""
import ast, os, sqlite3, types, inspect
from traceback import print_exc
from luna_profile import PROFILE, build
from prepare import *
def norm(s):return re.sub(r'[\s\x00-\x08\x0b-\x1f]+','',unicodedata.normalize('NFKC',s))
def native(path,cls_or_fn,env):
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    obj=next(n for n in tree.body if getattr(n,'name',None)==cls_or_fn)
    exec(compile(ast.Module(body=[obj],type_ignores=[]),str(path),'exec'),env)
    return env[cls_or_fn]
def main():
    cfg=load(ROOT/'settings.json');lunaroot=Path(cfg['luna_root']); nativepath=lunaroot/'LunaTranslator'
    records=load(ROOT/'data/records.json');byid={r['id']:r for r in records}
    for name in ('draft','polished'):
        same_stage={}
        for fp in sorted((ROOT/'results'/name).glob('*.tsv')):
            for v in readtsv(fp):
                r=byid[v['id']]
                if r['ja']!=v['ja']:raise ValueError(v['id'])
                if not v['zh'].strip():raise ValueError('Empty translation: '+v['id'])
                if v['id'] in same_stage and same_stage[v['id']]!=v['zh']:raise ValueError('Conflicting stage outputs: '+v['id'])
                same_stage[v['id']]=v['zh']
                if not r['zh'] or r.get('stage'):r.update(zh=v['zh'],stage=name)
    corrections=readtsv(ROOT/'context/translation-review.tsv')
    for change in corrections:
        row=byid[change['id']]
        if row['ja']!=change['ja'] or row['zh']!=change['previous'] or not change['zh'].strip() or not change['reason'].strip():
            raise ValueError('Inconsistent manual review at '+row['id'])
        row.update(zh=change['zh'],stage='人工复核')
    source=defaultdict(set);pending=Counter(); conflicts={}
    for r in records:
        if r['zh']:source[r['ja']].add(r['zh'])
        else:pending[r['ja']]+=1
    nativejson=load(next(O.glob('*0066_Luna.json')))
    pages=load(ROOT/'analysis/pages.json');match=defaultdict(list)
    with_name=defaultdict(list)
    for g in pages:
        if g['text']:match[norm(g['text'])].append(g)
        if g['speaker']:with_name[norm(''.join(byid[i]['ja'] for i in g['rows']))].append(g)
    dbc=sorted((lunaroot/'cache/translation_record').glob('瑠璃_*.sqlite'))
    hook=[]
    for db in dbc:
        with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:hook+=list(c.execute('select id,source,origin from artificialtrans order by id'))
    # The loader searches exact text. Bake variants only when observed or corroborated by a VM group.
    witnessed=set()
    binaries={}
    def form(g):
        s=g['block']
        if s not in binaries:binaries[s]=(D/'scripts'/f'SALL_{s:04d}.bin').read_bytes()
        b=binaries[s];p=g['pc']
        return tuple(b[p+i*6:p+i*6+4].hex() for i in range(len(g['rows']))),g['following'][:4]
    for rid,solved,raw in hook:
        for g in with_name.get(norm(solved),[]):
            parts=[byid[i] for i in g['rows']]
            if all(p['zh'] for p in parts):source[solved].add(''.join(p['zh'] for p in parts))
        gs=match[norm(solved)]
        for g in gs:
            parts=[byid[i] for i in g['rows'] if byid[i]['kind']!='name']
            if not g['speaker'] and len(parts)>1 and g['text']==solved:witnessed.add(form(g))
            if parts and all(p['zh'] for p in parts):source[solved].add(''.join(p['zh'] for p in parts))
    template_keys=set()
    for g in pages:
        if len(g['rows'])<2 or g['speaker'] or form(g) not in witnessed:continue
        parts=[byid[i] for i in g['rows']]
        if all(p['zh'] for p in parts):
            source[g['text']].add(''.join(p['zh'] for p in parts))
            template_keys.add(g['text'])
    for ja,zh in nativejson.items():
        if any(byid[c['id']]['ja']==ja for c in corrections):
            continue
        if ja in source:
            # Preserve evidence of divergent legacy values; never silently pick the last value.
            source[ja].add(zh)
        elif any(g['text']==ja for g in match.get(norm(ja),[])):
            source[ja].add(zh)
    export={}
    for ja,options in source.items():
        if len(options)==1:export[ja]=next(iter(options))
        else:conflicts[ja]=sorted(options)
    target=ROOT/'luna/Ruriiro_zh.json';put(target,export);put(ROOT/'luna/conflicts.json',conflicts)
    _,uid=build()
    saves=load(PROFILE/'savegamedata_5.3.1.json')[1]
    gobject=types.SimpleNamespace(base=types.SimpleNamespace(gameuid=uid))
    env=dict(basetrans=object,os=os,json=json,gobject=gobject,savehook_new_data=saves)
    handler=native(nativepath/'translator/rengong.py','TS',env)()
    handler.config=load(PROFILE/'translatorsetting.json')['rengong']['args']
    handler.init()
    pair=native(nativepath/'myutils/post.py','_2_f',dict(Counter=Counter))
    post=native(nativepath/'myutils/post.py','POSTSOLVE',dict(globalconfig=load(PROFILE/'config.json'),postprocessconfig={},gobject=gobject,savehook_new_data=saves,processfunctions={'_2':pair},inspect=inspect,print_exc=print_exc))
    cases=[]
    for no,solved,raw in hook:
        if not raw:continue
        clean=post(raw,isFromHook=True)
        rendered=handler.translate(clean)
        cases.append(dict(id=no,hook=raw,source=solved,filter_exact=clean==solved,hit=bool(rendered),zh=rendered,groups=[g['rows'] for g in match.get(norm(solved),[])+with_name.get(norm(solved),[])]))
    report=dict(keys=len(export),legacy_keys=len(nativejson),legacy_unexported=sum(k not in export for k in nativejson),conflicting_keys=len(conflicts),partly_untranslated_contexts=sum(k in pending for k in export),game_hook_records=len(hook),tests=cases,unknown_falls_back=handler.translate('【照合試験・未登録テキスト】') is None)
    report['keys_from_attested_instruction_shape']=len(template_keys)
    report['raw_pair_roundtrip_all']=bool(cases) and all(c['filter_exact'] for c in cases)
    report['profile_game_path_loaded']=handler.unsafegetcurrentgameconfig()==(str(target),)
    put(ROOT/'luna/legacy-held.json',{k:v for k,v in nativejson.items() if k not in export})
    put(ROOT/'reports/luna.json',report)
    tsv(ROOT/'results/current.tsv',['id','ja','zh','stage'],[(r['id'],r['ja'],r['zh'],r.get('stage','既有定稿')) for r in records if r['zh']])
    print({k:v for k,v in report.items() if k!='tests'},'matched',sum(c['hit'] for c in cases))
if __name__=='__main__':main()
