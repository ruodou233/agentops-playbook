"""只读检查单次资讯采集，参数为 run 目录。"""
import json,sys
from pathlib import Path
from collections import Counter
from datetime import datetime,timedelta,timezone
d=Path(sys.argv[1])
day=d.parent.name
def read(n,kind=dict):
    try:
        x=json.loads((d/(n+'.json')).read_text())
        if isinstance(x,kind): return x
    except (OSError,ValueError): pass
    print(n,'缺失或无效')
    return kind()
def show(label,expected,ok):
    print(label,len(expected & ok),'/',len(expected),'缺',sorted(expected-ok))
b=read('buzz-meta')
c=Counter(x['source'] for x in read('buzz-all',list))
show('社区',set('hn github hf:models hf:spaces v2ex reddit:politics reddit:ai reddit:tech reddit:games'.split()),{k for k,v in b.get('sources',{}).items() if v.get('success') and c[k] and v.get('count')==c[k]})
s=read('scan-meta')
q=s.get('sources',[])
print('市场',s.get('date'),s.get('coverage'),sum(bool(x['ok']) for x in q),'/',len(q) or '缺明细',[x['name'] for x in q if not x['ok']])
if len(read('all',list))!=s.get('totalMarkets') or not q or s.get('date')!=day or s.get('status')!='complete':print('市场需复核')
a=read('appstore-changes')
show('商店',{i+'-'+j for i in ['us','cn'] for j in ['free','paid','grossing']},{k for k,v in a.get('charts',{}).items() if a.get('sources',{}).get(k)=='ok' and len({x['id'] for x in v.get('top',[])})==30})
m=read('mod-all')
r=m.get('scopes',[])
cfg=json.loads((Path(__file__).parent/'polymarket-watch/modwatch-config.json').read_text())
if len({x.get('rank_scope') for x in r})!=cfg['steam_game_count']+2 or not m.get('items'):print('MOD 范围或数据不足')
print('MOD',sum(bool(x.get('success')) for x in r),'/',len(r),[x.get('rank_scope') for x in r if not x.get('success')])
for n,t in [('商店',a.get('generated_at','')[:10]),('MOD',m.get('observed_at')),('社区',str(datetime.fromisoformat(b['generated_at'].replace('Z','+00:00')).astimezone(timezone(timedelta(hours=8))).date()) if b.get('generated_at') else None)]:
    if t!=day: print(n,'缺日期或日期不符')
