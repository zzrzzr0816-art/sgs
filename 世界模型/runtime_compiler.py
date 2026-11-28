"""Offline authoring-to-runtime compiler and compact template loader."""
import copy
import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def skill_class_for(skill):
    """Compile source labels separately from event activation mechanics."""
    from .core import UnsupportedRule
    text=skill['source_text'].lstrip()
    labels={'锁定技':'LOCKED','限定技':'LIMITED','觉醒技':'AWAKEN'}
    kind=next((value for label,value in labels.items() if text.startswith(label)), 'NORMAL')
    program=skill['executable_ir']
    if bool(program.get('limited')) != (kind=='LIMITED'):
        raise UnsupportedRule('Limited skill label and IR disagree: '+skill['skill_id'])
    if kind=='LIMITED' and (program.get('limit')!=1 or program.get('limit_scope')!='MATCH'):
        raise UnsupportedRule('Limited skill requires one MATCH-scoped use: '+skill['skill_id'])
    if kind=='LOCKED' and (program.get('optional') or any(h.get('optional') for h in program.get('listeners',[]))):
        raise UnsupportedRule('Locked skill cannot have an optional trigger: '+skill['skill_id'])
    return kind


def compile_character(source,review=True):
    """Compile without writing; review=False never bypasses executable bindings.

    Non-executable authoring/kernel models remain available for inspection.
    Every EXECUTABLE skill, including a partial character's reviewed subset,
    must resolve its exact source-bound program even in that inspection path.
    """
    from .core import UnsupportedRule
    from .program_registry import resolve_program
    skills=[]
    for skill in source['skills']:
        executable=skill['status']=='EXECUTABLE'
        if executable:
            from .skill_branches import validate_branches
            validate_branches(skill)
        notes=skill.get('rule_notes',[]) if executable else []
        if notes:
            if not isinstance(notes,list) or any(not isinstance(n,str) for n in notes):
                raise UnsupportedRule('Character rule notes must be a list of strings')
            expected={'program_sha256':digest(skill['executable_ir']),'notes_sha256':digest(notes)}
            if skill.get('rule_notes_binding')!=expected:
                raise UnsupportedRule('Character notes changed; authoring review required: '+skill['skill_id'])
        if executable:
            from .timing import validate_contract,contract_for
            validate_contract(skill)
            program=resolve_program(skill['skill_id'],skill['name'],template_id=source['template_id'],
                general_id=source['general_id'],executable_ir=skill['executable_ir'],source_text=skill['source_text'])
            if any(skill.get(key)!=value for key,value in contract_for(program).items()):
                raise UnsupportedRule('Activation/timing does not match reviewed rule')
        item={'skill_id':skill['skill_id'],'name':skill['name'],'status':skill['status']}
        if skill.get('granted_only'):
            # Present in the template so a later awakening/transfer can install
            # it, but inert until the owner actually gains it.
            item['granted_only']=True
        if executable:
            item['skill_class']=skill_class_for(skill)
            item.update({key:copy.deepcopy(skill[key]) for key in ('activation_type','timing','optional','priority')})
            item['executable_ir']=copy.deepcopy(skill['executable_ir'])
            item['event_branches']=copy.deepcopy(skill['event_branches'])
            item['resolution_links']=copy.deepcopy(skill['resolution_links'])
            if skill['executable_ir'].get('kernel_constraints'):
                # A reviewed program may declare a kernel-level restriction that
                # the shared world checks directly (for example 帷幕).
                item['kernel_constraints']=copy.deepcopy(skill['executable_ir']['kernel_constraints'])
            if notes: item['rule_notes']=copy.deepcopy(notes)
        elif skill['name']=='帷幕' and skill['source_text'].strip()=='锁定技，你不能被选择为黑色锦囊牌的目标。':
            item['kernel_constraints']={'black_trick_target_prohibited':True}
        skills.append(item)
    stats=source['base_state']
    from .phase_system import resolve as resolve_phase_profile
    phase_profile=resolve_phase_profile(source.get('phase_profile'))
    declared=phase_profile.get('declared_by_skill')
    if declared is not None and not any(s['skill_id']==declared for s in source['skills']):
        raise UnsupportedRule('phase_profile.declared_by_skill is not a skill of this character')
    from .card_needs import compile_needs
    needs=compile_needs(skills)
    for s in skills:
        if s['skill_id'] in needs:s['card_needs']=needs[s['skill_id']]
    runtime={'schema_version':'runtime-character/1.0','template_id':source['template_id'],
        'general_id':source['general_id'],'execution_status':source['execution_status'],
        'base_state':{key:stats.get(key) for key in ('initial_hp','max_hp','initial_armor','gender','faction')},
        'skills':skills}
    # Absent declaration means the shared six-phase default; keeping it implicit
    # leaves already compiled runtime files byte-identical.
    if source.get('phase_profile') is not None:
        runtime['phase_profile']=phase_profile
    return runtime


def compile_all(root):
    root=Path(root)
    source_index=json.loads((root/'角色索引.json').read_text(encoding='utf8'))
    runtime_rows=[]; audit=[]; outputs=[]
    for row in source_index['characters']:
        if row['execution_status']!='EXECUTABLE': continue
        source=json.loads((root/row['path']).read_text(encoding='utf8'))
        runtime=compile_character(source)
        if any(s['status']!='EXECUTABLE' for s in runtime['skills']):
            raise ValueError('Executable character contains uncompiled skill')
        path=Path(row['template_id']+'.json')
        # One short JSON line per skill; pretty explanations stay in source.
        lines=['{', '  "schema_version": "runtime-character/1.0",']
        for key in ('template_id','general_id','execution_status','base_state'):
            lines.append('  '+json.dumps(key)+': '+json.dumps(runtime[key],ensure_ascii=False,separators=(',',':'))+',')
        if 'phase_profile' in runtime:
            lines.append('  "phase_profile": '+json.dumps(runtime['phase_profile'],ensure_ascii=False,separators=(',',':'))+',')
        lines.append('  "skills": [')
        lines.extend('    '+json.dumps(s,ensure_ascii=False,separators=(',',':'))+(',' if i<len(runtime['skills'])-1 else '') for i,s in enumerate(runtime['skills']))
        lines.extend(['  ]','}'])
        outputs.append((root/path,'\n'.join(lines)+'\n'))
        sha=digest(runtime)
        runtime_rows.append({'template_id':row['template_id'],'path':path.as_posix(),'sha256':sha})
        audit.append({'template_id':row['template_id'],'source_path':row['path'],
            'authoring_sha256':digest(source),'original_sha256':source['source']['sha256'],
            'runtime_path':path.as_posix(),'runtime_sha256':sha,
            'skill_count':len(runtime['skills'])})
    for path,text in outputs: path.write_text(text,encoding='utf8')
    (root/'运行角色索引.json').write_text(json.dumps({'schema_version':'runtime-index/1.0','characters':runtime_rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    (root/'世界/角色编译记录.json').write_text(json.dumps({'schema_version':'character-compile-audit/1.0',
        'compiled_characters':len(audit),'compiled_skills':sum(a['skill_count'] for a in audit),'characters':audit},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    return audit


def load_character(root,tid,strict=True,authoring=False):
    from .core import RuleError,UnsupportedRule
    root=Path(root)
    if not authoring:
        index=json.loads((root/'运行角色索引.json').read_text(encoding='utf8'))
        row=next((row for row in index['characters'] if row['template_id']==tid),None)
        if row:
            runtime=json.loads((root/row['path']).read_text(encoding='utf8'))
            if runtime.get('schema_version')!='runtime-character/1.0' or runtime.get('template_id')!=tid or digest(runtime)!=row['sha256']:
                raise UnsupportedRule('Runtime template changed; compile reviewed source again')
            return runtime
        if strict:
            raise UnsupportedRule(f'{tid}: no compiled runtime character')
    index=json.loads((root/'角色索引.json').read_text(encoding='utf8'))
    row=next((row for row in index['characters'] if row['template_id']==tid),None)
    if not row: raise RuleError(f'Unknown character: {tid}')
    if strict and not authoring: raise UnsupportedRule(f'{tid}: no compiled runtime character')
    source=json.loads((root/row['path']).read_text(encoding='utf8'))
    if strict and source['execution_status']!='EXECUTABLE': raise UnsupportedRule('Character not executable')
    return compile_character(source,review=source['execution_status']=='EXECUTABLE')


def compile_rule_models(root):
    """Compile supplemental rule IR; never promote it into the game index."""
    from .structured_ir import compile_rule_character
    from .core import UnsupportedRule
    root = Path(root)
    index = json.loads((root/'规则IR/索引.json').read_text(encoding='utf8'))
    outputs = []
    for row in index['characters']:
        source = json.loads((root/row['source_path']).read_text(encoding='utf8'))
        if digest(source) != row['source_sha256'] or source['template_id'] != row['template_id']:
            raise UnsupportedRule('Supplemental source hash or identity changed')
        original = json.loads((root/row['original_source_path']).read_text(encoding='utf8'))
        if source['source'] != original['source'] or source['base_state'] != original['base_state']:
            raise UnsupportedRule('Supplemental model no longer matches supplied character')
        if len(source['skills']) != len(original['skills']):
            raise UnsupportedRule('Supplemental model changed source skill count')
        for authored, supplied in zip(source['skills'], original['skills']):
            text_sha = hashlib.sha256(supplied['source_text'].encode('utf8')).hexdigest()
            if (authored['source_text'] != supplied['source_text'] or
                    authored['skill_id'] != supplied['skill_id'] or authored['name'] != supplied['name'] or
                    authored['rule_ir']['source_sha256'] != text_sha):
                raise UnsupportedRule('Supplemental skill source binding changed')
        compiled = compile_rule_character(source)
        if source.get('mechanism_contracts'):
            manifest = json.loads((root/'规则IR/机制来源.json').read_text(encoding='utf8'))
            records = {r['mechanism_id']: r for r in manifest['mechanisms']}
            referenced = {m for s in source['skills'] for m in s['rule_ir'].get('mechanisms', [])}
            if referenced != set(source['mechanism_contracts']):
                raise UnsupportedRule('Character mechanism dependency mismatch')
            for mechanism, binding in source['mechanism_contracts'].items():
                record = records.get(mechanism)
                if record is None or binding != {'evidence_sha256': digest(record), 'contract': record['contract']}:
                    raise UnsupportedRule('User mechanism source binding changed')
        outputs.append((root/row['compiled_path'], compiled))
    for path, obj in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    for row, (_, obj) in zip(index['characters'], outputs):
        row['compiled_sha256'] = digest(obj)
    (root/'规则IR/索引.json').write_text(json.dumps(index, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    return [obj for _, obj in outputs]


def load_rule_character(root, tid):
    """Read complete compiled rule data for review/AI without reading source prose."""
    from .core import UnsupportedRule
    root = Path(root)
    index = json.loads((root/'规则IR/索引.json').read_text(encoding='utf8'))
    row = next((r for r in index['characters'] if r['template_id'] == tid), None)
    if row is None:
        raise UnsupportedRule('Character has no compiled supplemental rule model: '+tid)
    obj = json.loads((root/row['compiled_path']).read_text(encoding='utf8'))
    if (obj.get('schema_version') != 'structured-character-rules/1.0' or
            obj.get('template_id') != tid or digest(obj) != row.get('compiled_sha256')):
        raise UnsupportedRule('Compiled supplemental model changed; recompile reviewed source')
    return obj
