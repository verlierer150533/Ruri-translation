from prepare import *
# Standard names from the legacy translation take precedence. Kana names keep their spelling pending review.
TERMS={'博士':'博士','永輪陽子':'永轮阳子','陽子':'阳子','寿':'寿','瑠璃':'瑠璃','こるり':'こるり','若葉':'若叶','双葉':'双叶','雪那':'雪那','綾霞':'绫霞','香織':'香织','美弥':'美弥','恵':'惠','真名':'真名','由里乃':'由里乃','沢田':'泽田','真部':'真部','精霊石':'精灵石','お守り袋':'护身符袋','紙飛行機':'纸飞机','科学部':'科学部','神社':'神社','繁華街':'繁华街','校門':'校门','花屋':'花店','職員室':'教职员办公室'}
STYLE="""译成简体中文。保留信息、否定、动作主体和视角。男主独白的包袱常落在最后半句；保留先故作郑重再露馅的顺序。人物对话朗读时要自然。重复、拖音和停顿按其作用处理，不能逐个符号替换。抒情段落保留原有意象与留白。原文未揭晓身份的「？」保持匿名。人名「博士」不能一律译为学位。瑠璃与こるり分开；后者暂保留假名。敬称按场合决定，保留疏亲差别。系统按钮简短，数值、变量与格式控制符原样保留。相同原文可随路线变化。已定稿 0064–0066 用作语感参照。"""
def build():
    a=load(ROOT/'data/records.json');scenes=load(ROOT/'context/scenes.json');pages=load(ROOT/'analysis/pages.json')
    by=defaultdict(list); speakers=defaultdict(list)
    for r in a:
        by[r['block']].append(r)
        if r['name']:speakers[r['name']].append(r)
    profiles={}
    for name,rs in speakers.items():
        bio={}
        for pattern,title in [(r'アタシ|あたし|わたし|私|俺|オレ|僕|ボク|わし','自称用例'),(r'(?:さん|様|さま|センパイ|先輩|君|くん|ちゃん)','称呼用例'),(r'です|ます|だぜ|なのよ|かしら|だわ|っす','语尾用例')]:
            chosen=[];seen=set()
            for r in rs:
                hit=re.search(pattern,r['ja'])
                if hit and hit[0] not in seen:
                    chosen.append([r['id'],r['ja']]);seen.add(hit[0])
                    if len(chosen)==3:break
            bio[title]=chosen
        profiles[name]={'zh':TERMS.get(name,name),'name_status':'暂定' if name not in ('博士','陽子','寿') else '已有译稿','lines_with_direct_marker':len(rs),'examples':bio}
    put(ROOT/'context/characters.json',profiles)
    tsv(ROOT/'context/glossary.tsv',['ja','zh','evidence','policy'],[(ja,zh,next((r['id'] for r in a if ja in r['ja']),''),'候选；按语境选择' if ja!='こるり' else '暂保留假名，待审') for ja,zh in TERMS.items()])
    (ROOT/'context/style.md').write_text('# 翻译风格\n\n'+STYLE+'\n',encoding='utf8')
    examples={'0064:0C7C','0064:0D70','0064:2086','0064:2152'}
    (ROOT/'context/approved-examples.txt').write_text('\n'.join(f"{r['id']} {r['ja']} → {r['zh']}" for r in a if r['id'] in examples and r['zh']),encoding='utf8')
    if not (ROOT/'context/review-decisions.tsv').exists():
        tsv(ROOT/'context/review-decisions.tsv',['id','decision','reason'],[])
    motifs={}
    for term in ('幽霊','精霊石','紙飛行機','幼なじみ','引っ越し','花壇','ふりむけば隣に'):
        hits=[r for r in a if term in r['ja']]
        motifs[term]=[{'id':r['id'],'ja':r['ja']} for r in hits]
    put(ROOT/'context/motifs.json',motifs)
    links=[]; known={m['script_id'] for m in load(D/'manifest.json')}
    for s in known:
        b=(D/'scripts'/f'SALL_{s:04}.bin').read_bytes();ls,cs=struct.unpack_from('<HH',b,4);start=12+ls;c=b[start:start+cs]
        targets={v for _,v in struct.iter_unpack('<HH',b[12:start])}
        boundary=targets|{g['pc']-start+6*len(g['rows'])+2 for g in pages if g['block']==s and g['following'].startswith('0004')}
        for p in sorted(boundary):
            if p>=len(c):continue
            if c[p]==10 and c[p+1:p+2] in (b'\xff',b'\xfe'):
                size=1 if c[p+1]==255 else 2
                if p+2+size>len(c):continue
                target=int.from_bytes(c[p+2:p+2+size],'big')
                if target in known:links.append([s,hex(start+p),'load_script_candidate',target,'block','label/page boundary + immediate'])
            elif c[p]==8 and p+3<=len(c):
                dest=int.from_bytes(c[p+1:p+3],'big')
                if dest in targets:links.append([s,hex(start+p),'jump_candidate',hex(start+dest),'file_offset','target and source boundaries'])
    tsv(ROOT/'analysis/edges.tsv',['block','instruction_file_offset','kind','target','unit','basis'],links)
    label_by_block={s['block']:(s['label'] or f"块 {s['block']:04d}") for s in scenes}
    def neighbour(block):
        return {'block':block,'title':label_by_block.get(block,'控制块或无文本')}
    for sc in scenes:
        rs=by[sc['block']]
        # Extractive synopses stay distinct from authored plot facts.
        snippets=[]
        for startpos in (0,len(rs)//2,max(0,len(rs)-5)):
            row=next((r for r in rs[startpos:] if r['kind'] in ('dialogue','display_unattributed') and len(r['ja'])>=9),None)
            if row and row['id'] not in [t[0] for t in snippets]:snippets.append([row['id'],row['ja']])
        sc['anchor_quotes']=snippets;sc['next_candidates']=[x[3] for x in links if x[0]==sc['block'] and x[2]=='load_script_candidate']
        sc['outgoing_candidates']=[neighbour(x) for x in sorted(set(sc['next_candidates']))]
        sc['incoming_candidates']=[neighbour(x) for x in sorted({x[0] for x in links if x[3]==sc['block'] and x[2]=='load_script_candidate'})]
        sc['summary_type']='已读原文概括' if sc['summary'] else '原文摘录，未作剧情推断'
        sc['extractive_summary']=' / '.join(t for _,t in snippets)
    import routes
    routes.build(scenes,by)
    for sc in scenes:
        if sc['summary']:sc['summary_type']='已读原文概括'
    put(ROOT/'context/scenes.json',scenes)
    tsv(ROOT/'context/scene-cards.tsv',['block','label','stage','summary_type','summary_or_extract','before_candidates','after_candidates','source_anchors'],[
        [s['block'],s['label'],s['stage'],s['summary_type'],s['summary'] or s['extractive_summary'],
         ' / '.join(f"{x['block']:04d} {x['title']}" for x in s['incoming_candidates']),
         ' / '.join(f"{x['block']:04d} {x['title']}" for x in s['outgoing_candidates']),
         ' / '.join(i for i,_ in s['anchor_quotes'])] for s in scenes])
    tsv(ROOT/'context/endings.tsv',['block','ending_label','speakers','summary','anchors'],[(s['block'],s['label'],' / '.join(s['cast']),s['summary'],' '.join(a[0] for a in s['anchor_quotes'])) for s in scenes if s['stage']=='结局标记'])
    (ROOT/'context/world.md').write_text("""# 人物关系、地点与跨场景线索

0064:2108–21D6 的独白介绍永轮阳子。博士和阳子从小相识，两人的父辈有交情，博士也和阳子的兄长熟悉。0569:1436 中阳子自己把关系称作幼驯染。后者是角色对外的说法，不能替所有分支判定恋爱关系。若叶在 0085:10DE 使用「アタシ」并向人表达对真部的喜欢；双叶在 0485 的结局用姓加敬称招呼他。角色档案按同一显示组中的姓名标记取证。

公寓是博士开始独居的地方。0064 搬家谈话提到房间闹鬼；0064–0066 提供共同开场参照。0014 的地图列有学校、神社、花店等实际地点。0166:0D4A 绫霞把装着精灵石的护身符袋递到瑠璃面前；「綾霞様」和「綾霞さん」的区别要随说话人保留。0833 的「記憶　～精霊石～」是回顾标题；有文本对应，不能据此断言游戏从 0166 直接跳到 0833。

0083 是与こるり有关的结局，0354 以白色纸飞机收束，0715 的结尾呼应作品标题。现有证据中「紙飛行機」仅一处，先保留意象，不能把它写成已证实的早期伏笔。更多结局的标签、登场姓名与取证位置见 endings.tsv；共现不代表恋爱线归属。事件前后关系优先使用场内显示组和已验证的转移，不按编号串联。
""",encoding='utf8')
    print('Profiles',len(profiles),'edge candidates',len(links))
if __name__=='__main__':build()
