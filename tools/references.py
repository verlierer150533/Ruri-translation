"""Record verified local upstream checkouts. Optional --latest queries git refs, without switching versions."""
import argparse
import subprocess
from prepare import ROOT, put
REPOS={
    'GalTransl':'GalTransl/GalTransl',
    'LunaTranslator':'HIllya51/LunaTranslator',
    'AIL_Tools':'crskycode/AIL_Tools',
    'MyVisualNovelTransTools':'julixian/MyVisualNovelTransTools',
    'GARbro':'morkt/GARbro',
    'AILSOFT':'HOKORISAMA/AILSOFT-AIL-Engine-Tools',
}
def git(*args):
    return subprocess.check_output(['git',*map(str,args)],text=True,encoding='utf8',timeout=100).strip()
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--latest',action='store_true')
    args=parser.parse_args()
    report={}
    for name,repo in REPOS.items():
        path=ROOT/'references'/name
        record={'url':'https://github.com/'+repo,'installed_reference':git('-C',path,'rev-parse','HEAD')}
        if args.latest:record['remote_head']=git('ls-remote',record['url'],'HEAD').split()[0]
        else:record['remote_head_at_last_fetch']=git('-C',path,'rev-parse','origin/HEAD')
        report[name]=record
    put(ROOT/'reports/sources.json',report)
    print('Recorded',len(report),'upstream repositories')

