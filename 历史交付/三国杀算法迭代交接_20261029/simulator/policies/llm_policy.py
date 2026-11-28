# -*- coding: utf-8 -*-
"""LLM 大模型决策策略（调 API，显式选择本算法才联网）。

使用前设置环境变量（与仓库 decision_engine.model_policy 的 from_env 一致）：
    SGS_AI_API_KEY     —— API 密钥
    SGS_AI_BASE_URL    —— 例如 https://api.qiyuanapi.cc/v1
    SGS_AI_MODEL       —— 模型名，例如 deepseek-v4.1 / deepseek-flash
可选：
    SGS_AI_REASONING_EFFORT / SGS_AI_REASONING_TIMEOUT / SGS_AI_REASONING_MAX_TOKENS

GUI 里选「📥 LLM大模型(API)」做某队算法即可。注意：每个非唯一动作都会调一次 API，
一局几十到几百次调用，注意配额。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # D:\sgs

NAME = 'LLM大模型(API)'


class LLMPolicy:
    def __init__(self):
        from decision_engine.model_policy import AIConfig, ChatProvider
        from decision_engine.world_agent import WorldModelAgent
        cfg = AIConfig.from_env(max_calls=100000)
        self.agent = WorldModelAgent(ChatProvider(cfg), 'fast')
        self.name = 'LLM(' + cfg.model + ')'

    def choose(self, world, player, actions):
        obs = world.observe(player)
        action = self.agent.choose(obs, actions)
        return action, None


def available():
    """配置是否齐全（GUI 刷新时显示状态用）。"""
    import os
    return bool(os.environ.get('SGS_AI_API_KEY') and os.environ.get('SGS_AI_BASE_URL'))


def build(**kwargs):
    return LLMPolicy()
