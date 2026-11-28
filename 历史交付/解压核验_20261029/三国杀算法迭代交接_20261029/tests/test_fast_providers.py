import unittest
from unittest.mock import patch
from decision_engine.fast_providers import fast_config
from decision_engine.model_policy import AIError,ChatProvider

class FastProviderTests(unittest.TestCase):
    def test_missing_key_cannot_reuse_deepseek_key(self):
        with patch.dict('os.environ',{'DEEPSEEK_API_KEY':'another-vendor'},clear=True):
            for name in ('groq','cerebras'):
                with self.assertRaises(AIError):fast_config(name)

    def test_exact_endpoints_and_short_reasoning_protocol(self):
        with patch.dict('os.environ',{'GROQ_API_KEY':'test','CEREBRAS_API_KEY':'test'},clear=True):
            for name in ('groq','cerebras'):
                seen=[]
                def completion(payload):
                    seen.append(payload)
                    return {'choices':[{'finish_reason':'stop','message':{'content':'{}','reasoning':'test reasoning'}}]}
                config=fast_config(name)
                provider=ChatProvider(config,completion)
                provider.complete([],reasoning=True)
                self.assertEqual(config.action_budget_seconds,7)
                self.assertEqual(seen[0]['reasoning_effort'],'low')
                self.assertNotIn('thinking',seen[0])
                self.assertTrue(provider.last_metadata['reasoning_observed'])
