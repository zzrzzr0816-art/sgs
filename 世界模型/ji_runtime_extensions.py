"""Explicit, locally reviewed runtime extension modules; no identity dispatch."""
import importlib

MODULE_NAMES=('世界模型.general_mechanisms','世界模型.myth_mountain_mechanisms','世界模型.myth_fire_mechanisms','世界模型.myth_forest_mechanisms','世界模型.ji_draw_support','世界模型.ji_turn_growth','世界模型.ji_damage_guard','世界模型.ji_contest','世界模型.zhu_lu_mechanisms','世界模型.ji_talent_control','世界模型.ji_memory_support','世界模型.ji_martial_choices','世界模型.ji_zhaoyun','世界模型.limited_mou_mechanisms','世界模型.obligation_mechanisms','世界模型.myriad_mechanisms','世界模型.jie_mechanisms','世界模型.yi_mechanisms','世界模型.myth_yin_mechanisms','世界模型.jie_liegong_mechanisms','世界模型.myth_god_mechanisms','世界模型.myth_thunder_mechanisms','世界模型.limited_sp_mechanisms','世界模型.limited_shi_mechanisms','世界模型.limited_jie_mechanisms','世界模型.limited_xuan_mechanisms','世界模型.limited_zhu_mechanisms','世界模型.wanxiang_qian_mechanisms','世界模型.wanxiang_dui_mechanisms','世界模型.wanxiang_kan_mechanisms','世界模型.wanxiang_kun_mechanisms','世界模型.wanxiang_xun_mechanisms','世界模型.wanxiang_li_mechanisms','世界模型.wanxiang_gen_mechanisms','世界模型.wanxiang_zhen_mechanisms','世界模型.yijiang_mechanisms','世界模型.ji_series_mechanisms')
def modules():return [importlib.import_module(n) for n in MODULE_NAMES]
def expression(op,w,ctx,args):
    for m in modules():
        fn=getattr(m,'EXPRESSIONS',{}).get(op)
        if fn:return True,fn(w,ctx,args)
    return False,None
def effect(op,runtime,w,ctx,sid,node):
    for m in modules():
        fn=getattr(m,'EFFECTS',{}).get(op)
        if fn:fn(runtime,w,ctx,sid,node);return True
    return False
def active_options(w,owner,sid,program):
    for m in modules():
        if hasattr(m,'active_options'):
            result=m.active_options(w,owner,sid,program)
            if result is not None:return result
    return None
def choice_values(error,ref):
    for m in modules():
        if hasattr(m,'choice_values'):
            result=m.choice_values(error,ref)
            if result is not None:return result
    return None
def requirements(program):
    return [n for m in modules() for n in (m.requirements(program) if hasattr(m,'requirements') else [])]


def rescue_options(w,owner,target):
    for (pid,sid),data in w.standard_runtime.installed.items():
        if pid!=owner or not w.standard_runtime.enabled(w,owner,sid):continue
        for m in modules():
            if hasattr(m,'rescue_options'):
                for args in m.rescue_options(w,owner,sid,data['program'],target):yield sid,args


def activate_rescue(w,owner,sid,args):
    data=w.standard_runtime.installed.get((owner,sid))
    from .core import RuleError
    if not data or not w.standard_runtime.enabled(w,owner,sid):raise RuleError('Rescue skill unavailable')
    for m in modules():
        if hasattr(m,'rescue_options') and m.rescue_options(w,owner,sid,data['program'],owner):
            return m.activate_rescue(w.standard_runtime,w,owner,sid,data['program'],args)
    raise RuleError('No granted self-rescue skill')


def prepare_conversion(rt,w,owner,sid,program,cards,name):
    for m in modules():
        if hasattr(m,'prepare_conversion') and m.prepare_conversion(rt,w,owner,sid,program,cards,name):return True
    return False
