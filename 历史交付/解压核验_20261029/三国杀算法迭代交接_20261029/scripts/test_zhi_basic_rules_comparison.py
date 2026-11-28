"""24-call nonthinking ablation; refuses to overwrite an existing report."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_zhi_outcome_comparison import run


if __name__ == '__main__':
    run(rule_ablation=True)
