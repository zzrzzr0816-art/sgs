import sys
sys.path.insert(0, '.')
from world_model import myth_god_mechanisms  # noqa
from world_model.standard_runtime import PROGRAMS
from world_model.timing import contract_for
from world_model.skill_branches import branches_for

keys = [k for k in PROGRAMS if k.startswith('myth.shen')]
for key in sorted(keys):
    program = PROGRAMS[key]
    print(key, contract_for(program))
    print('  branches', [(b['activation_type'], b['timing'].get('event') if isinstance(b['timing'], dict) else b['timing']) for b in branches_for(program)])
