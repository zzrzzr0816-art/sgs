"""Source-known parent rules only; granted skill versions remain unresolved.

This is authoring IR, never an executable program or a replacement for the
legacy explicit skip record. Unknown child skills cannot resolve by name.
"""
import copy
import hashlib
from scripts.ji_zhi_rule_specs import O,S,C,X,R,F,spec,hook,target,enum,if_,NORMAL_USE
from world_model.structured_ir import SCHEMA
from world_model.runtime_compiler import digest


def author(source):
    granted=[{'name':name,'source_variant':None,'execution_status':'BLOCKED_SOURCE'}
             for name in ('奸雄','行殇','明鉴')]
    yinren=spec(hook('TURN_START',[
        F('LET',name='next_grant',value=X('SELECT',granted,{'index':X('STATE',O,'grant_index')})),
        F('GRANT_SKILL',player=O,skill=R('local.next_grant'),expires='MATCH_END',
          require_bound_executable_source=True,on_missing_source='BLOCK_ACTIVATION'),
        F('ADD_STATE',name='grant_index',value=1)],
        condition=X('AND',X('EQ',S,O),X('LT',X('STATE',O,'grant_index'),3)),
        costs=[F('SKIP_PHASE',player=O,phase='PLAY',turn='CURRENT_TURN'),
               F('SKIP_PHASE',player=O,phase='DISCARD',turn='CURRENT_TURN')],
        duration='MATCH_END'),states={'grant_index':{'initial':0,'scope':'MATCH'}},
        dependencies=['GRANTED_JIANXIONG_VARIANT_SOURCE_MISSING',
                      'GRANTED_XINGSHANG_VARIANT_SOURCE_MISSING',
                      'GRANTED_MINGJIAN_VARIANT_SOURCE_MISSING'])
    duoquan=spec(hook('PHASE_START_FINISH',[
        F('PRIVATE_VIEW',player=O,cards=X('PLAYER_CARDS',R('choice.target'),['HAND']),
          visible_to=[O],result='viewed_hand'),
        F('SUBSCRIBE',node='CARD_USING',
          condition=X('EQ',S,R('captured.target')),duration='NEXT_MATCHING_EVENT',
          consume='FIRST_USE_BY_CAPTURED_PLAYER_EVEN_CATEGORY_MISMATCH',
          captured={'target':R('choice.target'),'category':R('choice.category')},
          effects=[if_(X('EQ',X('CARD_PROPERTY',C,'category'),R('captured.category')),[
            F('NULLIFY_CARD_EFFECT',card=C,targets='ALL_CARD_TARGETS',preserve_paid_cost=True),
            F('SUBSCRIBE',node='AFTER_CARD_MOVE',duration='MATCH_END',
              captured={'watched_card':C,'card_subcards':X('CARD_SUBCARDS',C)},
              condition=X('IN',R('captured.watched_card'),X('GAINED_CARDS','DISCARD_PILE','EVENT')),
              consume='ONCE_WHEN_WATCHED_CARD_ENTERS_DISCARD',effects=[
                F('CHOOSE',id='reuse',player=O,optional=True,cases={
                  True:[F('REPLAY_CARD_EFFECTS',player=O,card=R('captured.watched_card'),
                    materials='ACTUAL_WATCHED_CARD_IN_DISCARD',
                    targets=R('choice.reuse_targets'),
                    validation=['SKILL_GRANTED_USE_WINDOW',*NORMAL_USE[1:]],
                    on_illegal='DO_NOT_USE')],False:[]})])])])],
        choices=[target(other=False),enum('category',['基本牌','锦囊牌','装备牌'])],
        duration='NEXT_MATCHING_EVENT'),dependencies=[
            'DUOQUAN_VIRTUAL_OR_MULTI_MATERIAL_CARD_REUSE_NOT_SPECIFIED'])
    bank={'隐忍':yinren,'夺权':duoquan}
    artifact={'schema_version':'structured-character-authoring/1.0',
        'template_id':source['template_id'],'general_id':source['general_id'],
        'base_state':copy.deepcopy(source['base_state']),'source':copy.deepcopy(source['source']),
        'mechanism_contracts':{},'skills':[]}
    for skill in source['skills']:
        ir=bank[skill['name']]
        ir.update(schema_version=SCHEMA,skill_id=skill['skill_id'],
                  source_sha256=hashlib.sha256(skill['source_text'].encode('utf8')).hexdigest())
        artifact['skills'].append({'skill_id':skill['skill_id'],'name':skill['name'],
            'source_text':skill['source_text'],'rule_ir':ir,'rule_ir_sha256':digest(ir)})
    return artifact
