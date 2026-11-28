"""80 matched calls using a requested 512-token reasoning budget, no retries."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_zhi_outcome_comparison import run


if __name__ == '__main__':
    run(rule_ablation=True, samples_per_mode=20,
        output_name='zhi_low_thinking512_repeat20_20261006', permutation_offset=2,
        thinking_budget=512, baseline_report_name='zhi_basic_rules_repeat20_20261006')
