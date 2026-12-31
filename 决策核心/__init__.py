# -*- coding: utf-8 -*-
"""决策核心：纯算法选将/评分（重建版）。"""
from .评分 import (CONTROL_K, CONTROL_MODE, POSITION_COEFF, SYNERGY_MARGIN,
                   general_names, general_profile, all_profiles, total_score,
                   tier_of, prior_score)
from .选将 import VERSION, evaluate_box, health_check, recommend

__all__ = ['CONTROL_K', 'CONTROL_MODE', 'POSITION_COEFF', 'SYNERGY_MARGIN',
           'general_names', 'general_profile', 'all_profiles', 'total_score',
           'tier_of', 'prior_score', 'evaluate_box', 'recommend',
           'health_check', 'VERSION']
