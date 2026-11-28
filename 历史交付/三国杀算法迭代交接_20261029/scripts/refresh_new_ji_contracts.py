from pathlib import Path
import sys,json
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.install_ji_characters import install
from scripts.sync_ji_progress import BASE
registry=json.loads((ROOT/'world_model/program_bindings.json').read_text(encoding='utf8'))
idx=json.loads((ROOT/'模型/运行角色索引.json').read_text(encoding='utf8'))
for row in idx['characters']:
 tid=row['template_id']
 if not tid.startswith('极/') or tid.rsplit('/',1)[-1] in BASE:continue
 source=json.loads((ROOT/'模型'/(tid+'.source.json')).read_text(encoding='utf8'))
 keys=[next(b['program_key'] for b in registry['bindings'] if b['skill_id']==s['skill_id']) for s in source['skills']]
 install(tid,keys);print(tid)
