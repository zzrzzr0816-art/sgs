"""Build live local Ji progress strictly from installed models and saved games."""
import json,sys,os,msvcrt
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.build_ji_model_catalog import build
BASE={'极孙尚香','极吕布','极张飞','极周瑜','极陆逊','极小乔','极郭嘉','极蔡文姬','极关羽','极马超'}
TESTED={'极何太后':11,'极诸葛亮':11,'极鲁肃':11,'极曹植':10,'极孙策':10,'极王异':6,'极许褚':8,'极曹操':13,'极董卓':13,'极袁绍':13,'极大乔':6,'极貂蝉':6,'极典韦':10,'极祝融':10,'极甄姬':6,'极太史慈':6,'极赵云':11}

def _sync():
 catalog=build();folder=ROOT/'模拟日志/联合搜索调试';games=[]
 seen=set()
 for path in sorted(list(folder.glob('seed_*_final.audit.json'))+list(folder.glob('seed_*_fixed.audit.json'))):
  data=json.loads(path.read_text(encoding='utf8'))
  if not data['terminal']['ended'] or data['errors']:continue
  replay=path.with_name(path.name.replace('.audit.json','.json'))
  if not replay.exists():continue
  if data['seed'] in seen:continue
  seen.add(data['seed'])
  trace=json.loads(replay.read_text(encoding='utf8'));state=trace['frames'][0]['state']
  tids=[v['character']['template_id'] for v in state['players'].values()]
  games.append({'seed':data['seed'],'lineup':tids,'actions':data['actions'],'replay':'联合搜索调试/'+replay.with_suffix('.html').name})
 rows=[]
 for r in catalog['characters']:
  played=[g for g in games if r['template_id'] in g['lineup']]
  rows.append({'name':r['name'],'template_id':r['template_id'],'installed':r['execution_status']=='EXECUTABLE',
   'source_gap':r['rule_dependencies'],'new_batch':r['name'] not in BASE and not r['rule_dependencies'],
   'specialized_tests_passed':r['name'] in TESTED or r['name'] in BASE,'games':played,'two_games_complete':len(played)>=2})
 now=datetime.now().astimezone().isoformat()
 result={'updated_at':now,'stats':catalog['stats'],'new_total':17,'new_installed':sum(r['new_batch'] and r['installed'] for r in rows),
  'new_two_games_complete':sum(r['new_batch'] and r['installed'] and r['two_games_complete'] for r in rows),'characters':rows,
  'notice':'两局通过仅代表这两局正常终局，不代表全部技能分支成熟；专项测试和全量回归分别验收。'}
 out=ROOT/'模型/极系列建模';(out/'验收进度.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 remaining=[r['name'] for r in rows if not r['installed'] and not r['source_gap']]
 (out/'下一批可接入.json').write_text(json.dumps({'status':'NOT_YET_INSTALLED' if remaining else 'ALL_SOURCE_COMPLETE_INSTALLED','remaining_characters':remaining},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 lines=['# 极将接入验收进度',f'更新时间：{now}',f"剩余17名：已安装{result['new_installed']}，两局通过{result['new_two_games_complete']}。",'','|武将|接入|专项测试|完整对局|状态|','|---|---|---|---:|---|']
 for r in rows:
  status='缺资料，跳过' if r['source_gap'] else '两局通过' if r['installed'] and r['two_games_complete'] else '待整局验证' if r['installed'] else '尚未接入'
  lines.append(f"|{r['name']}|{'已接入' if r['installed'] else '未接入'}|{'通过' if r['specialized_tests_passed'] else '待验证'}|{len(r['games'])}|{status}|")
 (out/'验收进度.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
 live=ROOT/'模拟日志/极将进度.json';temp=live.with_suffix('.'+str(os.getpid())+'.tmp');temp.write_text(json.dumps(result,ensure_ascii=False)+'\n',encoding='utf8');os.replace(temp,live)
 print(json.dumps({k:v for k,v in result.items() if k!='characters'},ensure_ascii=False))
def main():
 with (ROOT/'模型/极系列建模/progress-sync.lock').open('a+b') as lock:
  if lock.tell()==0:lock.write(b'0');lock.flush()
  lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_LOCK,1)
  try:return _sync()
  finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
if __name__=='__main__':main()
