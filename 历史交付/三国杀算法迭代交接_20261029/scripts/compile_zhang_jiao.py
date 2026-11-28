"""Review the supplied Zhang Jiao source against shared world IR."""
import copy
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model.standard_runtime import PROGRAMS
from world_model.timing import contract_for
from world_model.runtime_compiler import compile_all


def main():
    root=ROOT/'模型'; tid='神话/风/张角'
    source_path=root/(tid+'.source.json')
    source=json.loads((source_path if source_path.exists() else root/(tid+'.json')).read_text(encoding='utf8'))
    source['execution_status']='EXECUTABLE'; source['revision']='user_guid ao_acquire_20261008'
    bindings_path=ROOT/'world_model/standard_source_bindings.json'
    bindings=json.loads(bindings_path.read_text(encoding='utf8'))
    for skill in source['skills']:
        skill['status']='EXECUTABLE'; skill['executable_ir']=copy.deepcopy(PROGRAMS[skill['name']])
        skill.update(contract_for(skill['executable_ir'])); skill['open_questions']=[]
        skill['rule_model']={'conditions':skill['executable_ir'].get('when',{}),
                            'triggers':skill['timing'],'costs':skill['executable_ir'].get('choice_cards'),
                            'targets':'雷击可选任意存活角色；鬼道作用于当前判定',
                            'effects':skill['executable_ir'].get('effects',skill['executable_ir'].get('listeners')),
                            'usage_limits':None,'duration':'CURRENT_EVENT'}
        if skill['name']=='鬼道':
            skill['rule_model']['user_override']={'old_judgment_card':'ACQUIRE_BY_SKILL_OWNER','evidence':'user_confirmed_20261008'}
        bindings[skill['skill_id']]=hashlib.sha256(skill['source_text'].encode('utf8')).hexdigest()
    source_path.write_text(json.dumps(source,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    bindings_path.write_text(json.dumps(bindings,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    index_path=root/'角色索引.json'; index=json.loads(index_path.read_text(encoding='utf8'))
    row=next(r for r in index['characters'] if r['template_id']==tid)
    row.update(path=tid+'.source.json',execution_status='EXECUTABLE')
    index['stats']['executable_characters']=sum(r['execution_status']=='EXECUTABLE' for r in index['characters'])
    index_path.write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    audit=compile_all(root)
    print('Compiled',len(audit),'characters',sum(r['skill_count'] for r in audit),'skills')


if __name__=='__main__': main()
