"""Index branch-specific context using explicit title prefixes and read ending scenes."""
from collections import defaultdict

ENDINGS = {
    83: ('こるり', '瑠璃离开以后，两人默默走回家。博士抱住哭泣的こるり。'),
    84: ('こるり', '次日从感伤独白转到客厅，こるり在打游戏；最后有人叫着要再比一场。'),
    101: ('双葉／若葉', '中东的尾声里，双叶和若叶学习植物，支持博士的绿化计划。男主回忆与两人交往时的窘迫。'),
    102: ('双葉／若葉', '独白把得到双份幸福和分给两个人的责任并置；末尾再次提到沙漠恢复绿色。'),
    130: ('綾霞', '几天后的清晨准备出行，博士寻找瑠璃。送行与行李的笑点交错，列车到来。'),
    157: ('綾霞', '孩子们追赶嬉闹，碰倒相框，又争辩是谁弄破的；场面转到睡过头的惊叫。'),
    243: ('恵', '瑠璃离去后的房间里，男主的自问转入和惠的谈话；世界旋转与头晕构成收尾的双关。'),
    244: ('恵', '孩子们吵着争衣服，博士说她们都是自己和惠的孩子；有人喊着还想要个弟弟。'),
    306: ('香織', '博士怀着不安走近后院，叫对方老师。香织点头，春风吹过樱花。'),
    353: ('若葉', '数年后提起同学会。博士回望房门，觉得只有自己的时间停住了。'),
    354: ('若葉', '风中半梦半醒的博士面对久别与重逢。末尾的白色纸飞机应与此前的风声一起读。'),
    384: ('雪那', '雪那在继承仪式上成为雪女一族的族长。关于具备雪女资质的孩子已不再出生的独白，改变了仪式的意味。'),
    385: ('雪那', '农活的场面里出现美雪和瑠璃，博士试图说清那是农用机器人，随即发出惨叫。'),
    485: ('双葉', '双叶拖长音唤真部。博士观察到，她如今显得比以前有精神。'),
    486: ('双葉', '博士叫双叶不要太拼，她说想到了好故事的点子。绘本的话题最后被猫的动作打断。'),
    547: ('美弥', '博士和美弥的蛋糕店第二次开业。手工制作产量有限，引出博士发明的自动蛋糕机。'),
    611: ('陽子', '有了孩子后，博士和阳子在哺乳时拌嘴。末尾阳子称他是让人头疼的爸爸。'),
    715: ('瑠璃', '夏天到来，瑠璃说她回来了。收束处出现与结局标题相同的短语。'),
    716: ('瑠璃', '瑠璃说没关系的话被打断。博士惊呼她的名字，喘着气说自己的心脏都要停了。'),
    717: ('瑠璃', '怀孕的瑠璃走得摇摇晃晃，博士担心阶梯。场内还提到こるり，两个名字要分清。'),
}

def build(scenes, by):
    from prepare import ROOT, put, tsv
    families=defaultdict(list)
    repeated=defaultdict(list)
    for s in scenes:
        b=s['block']; label=s['label']; prefix=label.partition('・')[0] if '・' in label else ''
        family=''
        if b in ENDINGS:
            assert s['stage']=='结局标记'
            family,summary=ENDINGS[b]
            s['summary']=summary
        elif prefix=='ＯＰ':family='共通开场'
        elif prefix in ('こるり','綾霞','恵','香織','若葉','雪那','双葉','美弥','陽子','瑠璃'):family=prefix
        if family:families[family].append(s)
        s['route_context']=''
        if label:repeated[label].append(s)
    cards=[]
    for family,members in families.items():
        endings=[s for s in members if s['stage']=='结局标记']
        for s in members:
            if s['block'] in ENDINGS: e='本结局：'+s['summary']
            elif family=='共通开场':e='搬家开场参照：博士开始独居，阳子和寿帮忙搬家，之后夜里听到异响。'
            else:e='同一人物主题下的结局参照（结局可能互斥，不能提前泄露）：'+' / '.join(x['label']+' '+x['summary'] for x in endings)
            s['route_context']=family+'；'+e
        cards.append(dict(topic=family,blocks=[s['block'] for s in members],endings=[{'block':s['block'],'summary':s['summary'],'evidence':s['anchor_quotes']} for s in endings]))
    put(ROOT/'context/route-topics.json',cards)
    duplicates=[]
    for label,group in repeated.items():
        for i,x in enumerate(group):
            for y in group[i+1:]:
                a=[r['ja'] for r in by[x['block']] if r['kind'] not in ('name','label_candidate')]
                b=[r['ja'] for r in by[y['block']] if r['kind'] not in ('name','label_candidate')]
                duplicates.append((label,x['block'],y['block'],len(a),len(b),len(set(a)&set(b)),a==b))
    tsv(ROOT/'analysis/repeated-scenes.tsv',['label','block_a','block_b','rows_a','rows_b','common_exact_strings','same_sequence'],duplicates)
