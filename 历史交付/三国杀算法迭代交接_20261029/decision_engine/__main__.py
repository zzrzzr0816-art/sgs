import argparse
import json
import sys
from pathlib import Path
from .engine import DecisionEngine

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="三国杀2v2军师 JSON/JSONL")
    parser.add_argument("input", nargs="?", help="JSON或JSONL文件，默认stdin")
    parser.add_argument("--audit", help="内部审计JSONL文件")
    parser.add_argument("--generals", default="generals")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--ai", action="store_true", default=False, help="显式启用历史模型桥接；纯算法模式不需要此选项")
    mode.add_argument("--heuristic", action="store_false", dest="ai", help="默认：历史桥接基础评分；统一世界最大收益搜索用 python -m decision_engine.algorithm")
    parser.add_argument("--max-calls", type=int, default=40)
    args = parser.parse_args()
    policy = None
    if args.ai:
        from .model_policy import AIConfig, ChatProvider, ModelPolicy, AIError
        from .rules import RuleLibrary
        try:policy = ModelPolicy(ChatProvider(AIConfig.from_env(max_calls=args.max_calls)), RuleLibrary(args.generals))
        except AIError as error:parser.error(str(error))
    engine = DecisionEngine(args.generals, model_policy=policy)
    text = Path(args.input).read_text(encoding="utf-8-sig") if args.input else sys.stdin.read()
    try:
        messages = [json.loads(text)]
    except json.JSONDecodeError:
        messages = [json.loads(line) for line in text.splitlines() if line.strip()]
    for message in messages:
        try:
            result = engine.recommend_latest(message)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            result = engine._output(message if isinstance(message, dict) else {}, "need_info", missing=[f"输入格式无效: {error}"])
        print(json.dumps(result, ensure_ascii=False))
    if args.audit:
        with Path(args.audit).open("a", encoding="utf-8") as stream:
            for row in engine.audit:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")

if __name__ == "__main__":
    main()
