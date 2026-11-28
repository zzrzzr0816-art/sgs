"""Compile reviewed authoring files without rebuilding general source data."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from 世界模型.runtime_compiler import compile_all

if __name__=='__main__':
    rows=compile_all(ROOT/'武将建模')
    print(f'Compiled {len(rows)} characters / {sum(row["skill_count"] for row in rows)} skills')
