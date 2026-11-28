"""Shared virtual-card attribute policies; unresolved rank stays unresolved."""
DEFAULT_TRANSFORMATION={'suit_policy':'NONE','rank_policy':'UNRESOLVED','color_policy':'MATERIAL_COLOR_AGREEMENT'}


def attributes(world,owner,subcards,policy,context='use'):
    from .core import UnsupportedRule
    if not isinstance(policy,dict) or set(policy)!=set(DEFAULT_TRANSFORMATION):
        raise UnsupportedRule('Virtual card requires three explicit attribute policies')
    values={}
    for prop in ('suit','rank','color'):
        mode=policy[prop+'_policy']
        if mode in ('NONE','UNRESOLVED'): values[prop]=None
        elif mode=='INHERIT_SINGLE':
            if len(subcards)!=1: raise UnsupportedRule('Single-card inheritance requires exactly one material')
            values[prop]=world.effective(subcards[0],prop,owner,context)
        elif prop=='color' and mode=='MATERIAL_COLOR_AGREEMENT':
            colors=[world.effective(c,'color',owner,context) for c in subcards]
            if not colors or any(c not in ('red','black') for c in colors):
                raise UnsupportedRule('Material color policy requires confirmed red/black material colors')
            values[prop]=colors[0] if len(set(colors))==1 else None
        else: raise UnsupportedRule('Unknown virtual-card attribute policy')
    return values
