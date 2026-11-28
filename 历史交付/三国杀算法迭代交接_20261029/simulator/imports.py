"""Import policy plugins and compiler-supported characters without changing 模型/."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent


def import_policy(source, folder=None):
    source = Path(source)
    if source.suffix.lower() != '.py':
        raise ValueError('算法请选择 Python .py 文件，提供 build() 和 choose() 接口')
    # Validate the protocol before copying; imports are trusted local algorithm code.
    spec = importlib.util.spec_from_file_location('sim_import_'+uuid.uuid4().hex, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    if not callable(getattr(module, 'build', None)):
        raise ValueError('算法缺少 build() 函数，请参考 simulator/policies/my_algorithm_template.py')
    folder = Path(folder or HERE/'policies'); folder.mkdir(exist_ok=True)
    target = folder / source.name
    if target.resolve() == source.resolve():
        return target
    if target.exists():
        target = folder / (source.stem+'_'+uuid.uuid4().hex[:6]+'.py')
    shutil.copy2(source, target)
    return target


def import_character(source, folder=None):
    from world_model.runtime_compiler import compile_character, digest
    from world_model.card_needs import compile_needs
    from world_model import GameWorld
    import tempfile
    source = Path(source)
    obj = json.loads(source.read_text(encoding='utf-8-sig'))
    if obj.get('schema_version') == 'runtime-character/1.0':
        # Runtime imports must still have all executable fields; the installer
        # validates exact skill identity/IR, timing and branch contracts below.
        runtime = obj
        needs = compile_needs(runtime['skills'])
        for skill in runtime['skills']:
            if skill['skill_id'] in needs:
                skill['card_needs'] = needs[skill['skill_id']]
    elif obj.get('schema_version') == 'character-template/1.0':
        runtime = compile_character(obj)
    else:
        raise ValueError('请选择角色 .source.json 或 runtime-character/1.0 文件；纯技能文字不能自动执行')
    if runtime.get('execution_status') != 'EXECUTABLE' or any(s.get('status') != 'EXECUTABLE' for s in runtime['skills']):
        raise ValueError('该角色还有未实现的技能，不能作为完整可执行角色导入')
    stats=runtime['base_state']
    if any(type(stats.get(k)) is not int for k in ('initial_hp','max_hp','initial_armor')) or not (0<stats['initial_hp']<=stats['max_hp']) or stats['initial_armor']<0:
        raise ValueError('角色初始体力、体力上限、护甲数据无效')
    with tempfile.TemporaryDirectory(prefix='sgs_character_import_') as tmp:
        tmp = Path(tmp)
        (tmp/'character.json').write_text(json.dumps(runtime,ensure_ascii=False),encoding='utf-8')
        (tmp/'运行角色索引.json').write_text(json.dumps(dict(characters=[dict(template_id=runtime['template_id'],path='character.json',sha256=digest(runtime))])),encoding='utf-8')
        GameWorld([runtime['template_id']]*4, model_root=tmp)
    folder = Path(folder or HERE/'characters'); folder.mkdir(exist_ok=True)
    # Names never become paths; preserve imports as detached compiled templates.
    target = folder/(uuid.uuid4().hex+'.json')
    target.write_text(json.dumps(runtime,ensure_ascii=False,indent=2),encoding='utf-8')
    return runtime['template_id'], target


def imported_characters(folder=None):
    result = {}
    for path in sorted(Path(folder or HERE/'characters').glob('*.json'), key=lambda p:p.stat().st_mtime_ns):
        obj = json.loads(path.read_text(encoding='utf-8'))
        result[obj['template_id']] = obj
    return result


def prepare_model_root(target, imports=None):
    """A per-run compiled overlay keeps original model indices untouched."""
    from world_model.runtime_compiler import digest
    target = Path(target)
    rows = json.loads((ROOT/'模型/运行角色索引.json').read_text(encoding='utf-8'))['characters']
    templates = {r['template_id']:json.loads((ROOT/'模型'/r['path']).read_text(encoding='utf-8')) for r in rows}
    templates.update(imports if imports is not None else imported_characters())
    index = []
    for i,(tid,obj) in enumerate(templates.items()):
        path = f'character_{i}.json'
        (target/path).write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8')
        index.append(dict(template_id=tid,path=path,sha256=digest(obj)))
    (target/'运行角色索引.json').write_text(json.dumps(dict(schema_version='runtime-index/1.0',characters=index),ensure_ascii=False),encoding='utf-8')
    return target
