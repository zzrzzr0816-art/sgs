"""Shared safe probe copies; retain every event and timing node."""
import copy

class FrozenRules(dict):
    def __deepcopy__(self,memo):return self
    def __setitem__(self,*args):raise TypeError('Simulation rule data is immutable')
    def __delitem__(self,*args):raise TypeError('Simulation rule data is immutable')
    def clear(self):raise TypeError('Simulation rule data is immutable')
    def pop(self,*args):raise TypeError('Simulation rule data is immutable')
    def popitem(self):raise TypeError('Simulation rule data is immutable')
    def setdefault(self,*args):raise TypeError('Simulation rule data is immutable')
    def update(self,*args,**kwargs):raise TypeError('Simulation rule data is immutable')
    def __ior__(self,other):raise TypeError('Simulation rule data is immutable')

class FrozenValues(list):
    def __deepcopy__(self,memo):return self
    def __setitem__(self,*args):raise TypeError('Simulation rule data is immutable')
    def __delitem__(self,*args):raise TypeError('Simulation rule data is immutable')
    def append(self,*args):raise TypeError('Simulation rule data is immutable')
    def extend(self,*args):raise TypeError('Simulation rule data is immutable')
    def insert(self,*args):raise TypeError('Simulation rule data is immutable')
    def pop(self,*args):raise TypeError('Simulation rule data is immutable')
    def remove(self,*args):raise TypeError('Simulation rule data is immutable')
    def clear(self):raise TypeError('Simulation rule data is immutable')
    def sort(self,*args,**kwargs):raise TypeError('Simulation rule data is immutable')
    def reverse(self):raise TypeError('Simulation rule data is immutable')
    def __iadd__(self,other):raise TypeError('Simulation rule data is immutable')
    def __imul__(self,other):raise TypeError('Simulation rule data is immutable')

def readonly(value):
    if isinstance(value,dict):return FrozenRules({k:readonly(v) for k,v in value.items()})
    if isinstance(value,list):return FrozenValues(readonly(v) for v in value)
    return value

class CardCatalog(dict):
    def __deepcopy__(self,memo):
        # Physical Card dataclasses are frozen; ownership lives in copied zones.
        result=type(self)(self);memo[id(self)]=result;return result


class EventHistory(list):
    def __deepcopy__(self,memo):
        result=type(self)();memo[id(self)]=result
        for event in self:
            if event.status in ('RESOLVED','CANCELLED') and not event.payload.get('followup_available'):
                memo[id(event)]=event
                result.append(event)
            else:result.append(copy.deepcopy(event,memo))
        return result


class CommandHistory(list):
    def __deepcopy__(self,memo):
        result=type(self)(self);memo[id(self)]=result
        return result


def simulation_world(world):
    result=copy.deepcopy(world)
    result.events=EventHistory(result.events)
    result.commands=CommandHistory(result.commands)
    result.cards=CardCatalog(result.cards)
    result.card_definitions={k:readonly(v) for k,v in result.card_definitions.items()}
    result.templates={k:readonly(v) for k,v in result.templates.items()}
    result.standard_runtime.installed={k:readonly(v) for k,v in result.standard_runtime.installed.items()}
    result._disposable_search_branch=True
    return result


def branch(world,action):
    trial=copy.deepcopy(world)
    # Candidates come from legal_actions. Actual match actions still use step.
    trial.command('agent_action',action=copy.deepcopy(action))
    return trial
