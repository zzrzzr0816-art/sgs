"""Explicit, locally reviewed runtime extension modules; no identity dispatch."""
import importlib

MODULE_NAMES=('world_model.ji_draw_support','world_model.ji_turn_growth','world_model.ji_damage_guard','world_model.ji_contest','world_model.ji_talent_control','world_model.ji_memory_support','world_model.ji_martial_choices','world_model.ji_zhaoyun')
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
