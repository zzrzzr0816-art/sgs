"""Install only this source-bound character; preserve unrelated runtime files."""
import copy,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def install(tid,program_keys):
    from world_model.runtime_compiler import compile_character,digest
    from world_model.standard_runtime import PROGRAMS
    from world_model.skill_branches import branches_for,resolution_links
    from world_model.timing import contract_for
    root=ROOT/'模型';source_path=root/(tid+'.source.json')
    source=json.loads((source_path if source_path.exists() else root/(tid+'.json')).read_text(encoding='utf8'))
    raw=(ROOT/source['source']['path']).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==source['source']['sha256']
    registry_path=ROOT/'world_model/program_bindings.json'
    registry=json.loads(registry_path.read_text(encoding='utf8'))
    assert len(source['skills'])==len(program_keys)
    for skill,key in zip(source['skills'],program_keys):
        assert skill['source_text'] in raw.decode('utf8')
        program=copy.deepcopy(PROGRAMS[key]);skill.update(status='EXECUTABLE',executable_ir=program,
            event_branches=branches_for(program),resolution_links=resolution_links(program),**contract_for(program))
        binding=dict(skill_id=skill['skill_id'],name=skill['name'],template_id=tid,general_id=source['general_id'],
            source_text_sha256=hashlib.sha256(skill['source_text'].encode('utf8')).hexdigest(),
            program_key=key,program_sha256=digest(program),template_execution_status_at_review='EXECUTABLE')
        registry['bindings']=[b for b in registry['bindings'] if b['skill_id']!=skill['skill_id']]+[binding]
    source['execution_status']='EXECUTABLE'
    registry_path.write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    runtime=compile_character(source)
    source_path.write_text(json.dumps(source,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    lines=['{','  "schema_version": "runtime-character/1.0",']
    for key in ('template_id','general_id','execution_status','base_state'):
        lines.append('  '+json.dumps(key)+': '+json.dumps(runtime[key],ensure_ascii=False,separators=(',',':'))+',')
    lines.append('  "skills": [')
    lines.extend('    '+json.dumps(s,ensure_ascii=False,separators=(',',':'))+(',' if i<len(runtime['skills'])-1 else '') for i,s in enumerate(runtime['skills']))
    lines.extend(['  ]','}'])
    (root/(tid+'.json')).write_text('\n'.join(lines)+'\n',encoding='utf8')
    index_path=root/'运行角色索引.json';index=json.loads(index_path.read_text(encoding='utf8'))
    index['characters']=[r for r in index['characters'] if r['template_id']!=tid]+[
        dict(template_id=tid,path=tid+'.json',sha256=digest(runtime))]
    index_path.write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    author_path=root/'角色索引.json';author=json.loads(author_path.read_text(encoding='utf8'))
    row=next(r for r in author['characters'] if r['template_id']==tid)
    row.update(path=tid+'.source.json',execution_status='EXECUTABLE')
    author['stats']['executable_characters']=sum(r['execution_status']=='EXECUTABLE' for r in author['characters'])
    author_path.write_text(json.dumps(author,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    by_id={r['template_id']:r for r in index['characters']}
    index['characters']=[by_id[r['template_id']] for r in author['characters'] if r['execution_status']=='EXECUTABLE']
    index_path.write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    audit_path=root/'世界/角色编译记录.json';audit=json.loads(audit_path.read_text(encoding='utf8'))
    audit['characters']=[r for r in audit['characters'] if r['template_id']!=tid]+[dict(template_id=tid,
        source_path=tid+'.source.json',authoring_sha256=digest(source),original_sha256=source['source']['sha256'],
        runtime_path=tid+'.json',runtime_sha256=digest(runtime),skill_count=len(source['skills']))]
    audit.update(compiled_characters=len(audit['characters']),compiled_skills=sum(r['skill_count'] for r in audit['characters']))
    audit_path.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    ir_index_path=root/'规则IR/索引.json'
    ir_index=json.loads(ir_index_path.read_text(encoding='utf8'))
    for row in ir_index['characters']:
        if row['template_id']==tid:row['original_source_path']=tid+'.source.json'
    ir_index_path.write_text(json.dumps(ir_index,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return runtime

if __name__=='__main__':
    print('INSTALLED',install('极/武/极吕布',('ji.lvbu.wushuang','ji.lvbu.xiaohu'))['template_id'])
