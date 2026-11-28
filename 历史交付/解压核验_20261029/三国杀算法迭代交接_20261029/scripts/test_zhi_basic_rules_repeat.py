"""80 fresh calls: 20 blocks x 4 arms on the unchanged three public windows."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_zhi_outcome_comparison import run


if __name__ == '__main__':
    run(rule_ablation=True, samples_per_mode=20,
        output_name='zhi_basic_rules_repeat20_20261006', permutation_offset=2)
