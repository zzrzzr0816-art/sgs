"""Small declarative plugin executor shared by all character packages.

Only explicitly reviewed programs can be attached. No eval, Python snippets,
general-name branches, action scores, or automatically inferred text effects.
"""
from .core import RuleError, UnsupportedRule
from .timing import validate_contract


class SkillProgram:
    OPS = {'DAMAGE', 'LOSE_HP', 'RECOVER', 'DRAW', 'MOVE_CARDS', 'SWAP_SEATS',
           'CHANGE_CHARACTER', 'ADD_MODIFIER', 'MODIFY_EVENT', 'PREVENT_EVENT'}
    EFFECT_FIELDS = {
        'DAMAGE': {'source', 'target', 'amount', 'nature', 'card', 'skill'},
        'LOSE_HP': {'target', 'amount', 'source'}, 'RECOVER': {'target', 'amount', 'source'},
        'DRAW': {'player', 'count'},
        'MOVE_CARDS': {'uids', 'zone', 'owner', 'special', 'reason', 'actor', 'top'},
        'SWAP_SEATS': {'a', 'b'},
        'CHANGE_CHARACTER': {'player', 'template_id', 'hp_mode', 'preserve_marks'},
        'ADD_MODIFIER': {'property', 'value', 'operation', 'player', 'card', 'contexts', 'zone', 'expires', 'priority', 'source_skill'},
        'MODIFY_EVENT': {'field', 'operation', 'value'}, 'PREVENT_EVENT': set(),
    }
    EVENT_FIELDS = {'amount', 'nature', 'source', 'target'}

    def __init__(self, program):
        if program.get('status') != 'REVIEWED' or not program.get('source_sha256'):
            raise UnsupportedRule('Skill program requires reviewed source-linked IR')
        entries = validate_contract(program)
        if entries != [{'event': program.get('stage')}] or program['activation_type'] not in ('TRIGGERED_OPTIONAL', 'TRIGGERED_MANDATORY', 'LOCKED'):
            raise UnsupportedRule('Trigger program requires matching event timing and trigger type')
        if (program['activation_type'] == 'TRIGGERED_OPTIONAL') != bool(program.get('optional', False)):
            raise UnsupportedRule('Trigger type and optional flag disagree')
        for effect in program['effects']:
            if effect.get('op') not in self.OPS:
                raise UnsupportedRule('Unknown skill primitive')
            args = effect.get('args', {})
            if set(args)-self.EFFECT_FIELDS[effect['op']]:
                raise RuleError('Unknown primitive arguments')
            if effect['op'] == 'MODIFY_EVENT' and (args.get('field') not in self.EVENT_FIELDS or args.get('operation') not in ('SET', 'ADD')):
                raise RuleError('Unsupported event modification')
        for condition in program.get('conditions', []):
            if condition.get('field') not in ('source', 'target', 'event_type') or condition.get('op') not in ('EQ', 'NE'):
                raise UnsupportedRule('Unknown IR condition')
        self.program = program

    @staticmethod
    def resolve(value, owner, event):
        if value == '$OWNER': return owner
        if value == '$SOURCE': return event.source
        if value == '$TARGET': return event.target
        if isinstance(value, list): return [SkillProgram.resolve(x, owner, event) for x in value]
        if isinstance(value, dict): return {k: SkillProgram.resolve(v, owner, event) for k,v in value.items()}
        return value

    def attach(self, world, owner):
        skill_id = self.program['skill_id']
        def handler(w, event):
            p = w.players[owner]
            if not p.alive or skill_id in p.character.disabled_skills:
                return
            for c in self.program.get('conditions', []):
                match = getattr(event, c['field']) == self.resolve(c['value'], owner, event)
                if (c['op']=='EQ' and not match) or (c['op']=='NE' and match):
                    return
            # Optional skills must be driven by a choice window, never auto-selected.
            if self.program.get('optional', False):
                raise UnsupportedRule('Optional skill requires explicit choice continuation')
            for effect in self.program['effects']:
                args = self.resolve(effect.get('args', {}), owner, event)
                op = effect['op']
                if op == 'PREVENT_EVENT':
                    event.cancelled = True
                elif op == 'MODIFY_EVENT':
                    field, value = args['field'], args['value']
                    if field in ('source', 'target'):
                        if args['operation'] != 'SET': raise RuleError('Actor modification must SET')
                        setattr(event, field, value)
                    else:
                        event.payload[field] = value if args['operation']=='SET' else event.payload[field]+value
                else:
                    method = {'MOVE_CARDS': 'move_cards', 'SWAP_SEATS': 'swap_seats',
                        'CHANGE_CHARACTER': 'change_character', 'ADD_MODIFIER': 'add_modifier'}.get(op, op.lower())
                    getattr(w, method)(**args)
        world.triggers.register(self.program['stage'], skill_id, handler, self.program.get('priority', 0), owner=owner)

