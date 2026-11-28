"""Deadline-oriented algorithm policy; never changes strict MaximumGainSearch."""
from copy import deepcopy
import time

from .play_policy import choose_action
from .maximum_gain_search import MaximumGainSearch, SearchIncomplete


class RealtimeSearch:
    def __init__(self, decision_ms=350, max_nodes=1200, try_exact=False):
        if decision_ms<=0 or max_nodes<1:raise ValueError('invalid_realtime_budget')
        self.decision_ms=decision_ms;self.max_nodes=max_nodes;self.try_exact=try_exact

    def choose(self,world,actor):
        started=time.perf_counter()
        actions=world.legal_actions(actor)
        if not actions:raise ValueError('no_legal_actions')
        observation=world.observe(actor)
        selected,assessment=choose_action(observation,actions)
        report={'schema_version':'realtime-search/1.0','model_api_calls':0,
                'candidate_scope':'ALL_CANONICAL_LEGAL_ACTIONS','candidate_count':len(actions),
                'assessed_candidates':len(actions),'decision_method':'COMPLETE_PUBLIC_HEURISTIC_COMPARISON',
                'optimality':'APPROXIMATE_NOT_GLOBAL_OPTIMUM','strict_search_complete':False,
                'assessment':assessment,'selected_action':deepcopy(selected),'exact_attempt':None}
        remaining=self.decision_ms/1000-(time.perf_counter()-started)
        if self.try_exact and remaining>.02:
            solver=MaximumGainSearch(extra_actions=0,samples=1,max_nodes=self.max_nodes,
                                     max_seconds=remaining,finish_discard=False)
            try:
                selected,exact=solver.choose(world,actor)
                report.update(selected_action=deepcopy(selected),decision_method='COMPLETE_BOUNDED_RUNTIME_SEARCH',
                              optimality='FIXED_SCENARIOS_CURRENT_SETTLEMENT_ONLY',strict_search_complete=True,
                              exact_attempt=exact)
            except SearchIncomplete as error:
                # No partial runtime ranking affects selection: the baseline has
                # already compared every legal root under the same public metric.
                report['exact_attempt']=error.report
        report['elapsed_ms']=round((time.perf_counter()-started)*1000,3)
        report['budget_ms']=self.decision_ms
        report['budget_exceeded']=report['elapsed_ms']>self.decision_ms
        return selected,report
