"""One end-to-end entry check; strategy quality is outside this authored case."""
import json
import pytest
from screen_bridge.pipeline import local_policy_demo


def test_runnable_rule_world_demo_does_not_claim_real_game_evidence(tmp_path):
    root = tmp_path / "demo"
    result = local_policy_demo(root)
    assert result["status"] == "SIMULATED"
    assert result["rule_step_applied"] and result["replay_equal"]
    assert result["source_world_unchanged"]
    assert not result["real_input_sent"] and not result["live_ten_second_verified"]
    saved = json.loads((root / "result.json").read_text(encoding="utf-8"))
    assert saved["decision"]["root_complete"]
    assert not saved["decision"]["coverage"]["global_optimum_proven"]
    assert saved["source"] == "AUTHORED_SYNTHETIC_RULE_WORLD"
    with pytest.raises(FileExistsError):
        local_policy_demo(root)
