"""Build a game-only --userconfig for the installed Luna executable; keep the main profile intact."""
import argparse
import socket
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from prepare import ROOT, load, put

PROFILE=ROOT/'luna/profile'

def build():
    settings=load(ROOT/'settings.json')
    base=Path(settings['luna_root'])
    old=base/'userconfig'
    games=load(old/'savegamedata_5.3.1.json')[1]
    targets=[(uid,g) for uid,g in games.items() if '瑠璃色の雪' in g.get('title','') and Path(g.get('gamepath','')).is_file()]
    if len(targets)!=1:raise ValueError('Expected one installed game with matching title in the Luna profile')
    uid,g=targets[0]
    profile_file=PROFILE/'savegamedata_5.3.1.json'
    if profile_file.exists():
        configured=load(profile_file)[1][uid]
        if str(ROOT/'luna/Ruriiro_zh.json') not in configured.get('gamejsonfile',[]):raise ValueError('Existing dedicated profile points elsewhere')
        return base,uid
    defaults=base/'LunaTranslator/defaultconfig'
    conf=load(defaults/'config.json')
    live=load(old/'config.json')
    for k in ('codepage_value','sourcestatus2','languageuse2','srclang4','tgtlang4'):
        if k in live:conf[k]=live[k]
    conf.update(srclang4='ja',tgtlang4='zh',autoupdate=False)
    trs=load(defaults/'translatorsetting.json')
    loc=load(old/'translatorsetting.json')['sakura']['args']
    url=urlsplit(loc.get('API接口地址',''))
    local=url.hostname in ('127.0.0.1','localhost','::1') and url.scheme in ('http','https') and not url.username and not url.password
    for k,v in conf['fanyi'].items():
        if isinstance(v,dict):v['use']=k=='rengong' or (k=='sakura' and local)
    conf['fanyi']['rengong']['manual']=False
    if local:
        for k in ('API接口地址','model','prompt_version_1'):
            if k in loc:trs['sakura']['args'][k]=loc[k]
    trs['rengong']['args'].update(jsonfile=[],premtsimi2=100,skip_other_on_success=True)
    pair=load(defaults/'postprocessconfig.json')['_2']
    pair['use']=True
    pair['args']={'重复次数(若为1则自动分析去重)':2,'保持非重复字符':True}
    current={k:g[k] for k in ('gamepath','title','hook','hooksetting_private','needinserthookcode','embed_setting_private') if k in g}
    current.update(gamejsonfile=[str(ROOT/'luna/Ruriiro_zh.json')],textproc_follow_default=False,
                   save_text_process_info={'rank':['_2'],'postprocessconfig':{'_2':pair}})
    put(PROFILE/'config.json',conf)
    put(PROFILE/'translatorsetting.json',trs)
    put(profile_file,[[uid],{uid:current},[None],None,{'localedpath':{},'imagefrom':{}}])
    reachable=False
    if local:
        try:
            with socket.create_connection((url.hostname,url.port or (443 if url.scheme=='https' else 80)),timeout=1):reachable=True
        except OSError:pass
    put(ROOT/'reports/luna-profile.json',dict(game=g['title'],hook=[h[-2:] for h in g.get('hook',[])],profile=str(PROFILE),
        fallback='local sakura' if local else None,fallback_port_reachable_at_setup=reachable,
        original_similarity=load(old/'translatorsetting.json')['rengong']['args']['premtsimi2'],
        profile_similarity=100,original_luna_settings_written=False))
    return base,uid

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--start',action='store_true')
    args=parser.parse_args()
    base,uid=build()
    if args.start:
        subprocess.Popen([str(base/'LunaTranslator.exe'),'--userconfig',str(PROFILE),'--Exec',uid],cwd=base,creationflags=subprocess.CREATE_NO_WINDOW)
    else:print(PROFILE)

