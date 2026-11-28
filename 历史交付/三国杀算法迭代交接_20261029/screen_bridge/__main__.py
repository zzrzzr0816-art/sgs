"""Offline image-file recognition CLI; no mouse or keyboard input."""
import argparse
import json
from pathlib import Path

from decision_engine.offline_guard import no_network
from .recognition import recognize


def main():
    parser = argparse.ArgumentParser(description='微信三国杀本地模板识别，不调用模型、不执行点击')
    parser.add_argument('--image', required=True)
    parser.add_argument('--profile', default=str(Path(__file__).parent / 'profiles/wechat_431/profile.json'))
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    with no_network() as audit:
        report = recognize(args.image, args.profile)
    report['network'] = audit
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('识别结果：' + report['stage_zh'])
    for control in report['controls']:
        print(f"{control['label_zh']}：匹配分数 {control['score']}，窗口内位置 {control['center']}")
    print(report['reason_zh'])
    print('点击次数：0；模型 API 调用：0；网络审计：' + str(audit))
    return 0 if report['stage'] != 'UNKNOWN' else 2


if __name__ == '__main__':
    raise SystemExit(main())
