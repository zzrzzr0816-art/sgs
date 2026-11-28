"""Explicit provider credentials; never reuse one vendor's key for another."""
import os
from .model_policy import AIConfig,AIError

PROVIDERS={
    'groq':('GROQ_API_KEY','https://api.groq.com/openai/v1','openai/gpt-oss-20b'),
    'cerebras':('CEREBRAS_API_KEY','https://api.cerebras.ai/v1','qwen-3.8-27b'),
}

def fast_config(provider,max_calls=24,action_seconds=7):
    if provider not in PROVIDERS:raise AIError('unknown_fast_provider')
    key_name,base,model=PROVIDERS[provider]
    key=os.environ.get(key_name)
    if not key:raise AIError('missing_credential:'+key_name)
    return AIConfig(base,key,model=model,max_calls=max_calls,
                    reasoning_effort='low',reasoning_protocol='reasoning_effort',
                    realtime_actions=True,action_budget_seconds=action_seconds)
