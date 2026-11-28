# -*- coding: utf-8 -*-
"""从黄金牌库工作簿生成 data/卡牌数据/cards.json（CardLibrary）。

设计约束（开发文档 §25 / 手册『来源、边界』）：
  * 一切数值以工作簿原文为准，脚本只做结构化，不做规则推断；
  * 未录花色不得推断；带 * 的条目必须在 verification 中保留待复核说明；
  * 解析失败的行不得丢弃，须进入 unparsed_rows 并在退出码中体现。
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
XLSX = ROOT / "data" / "source" / "gold-card-library.xlsx"
OUT = ROOT / "data" / "cards" / "cards.json"
SCHEMA_VERSION = "1.0.0"
TZ = timezone(timedelta(hours=8))

# card_def_id 单一事实来源：牌名 -> 稳定 ASCII ID
CARD_IDS = {
    "杀": "slash",
    "火杀": "slash_fire",
    "雷杀": "slash_thunder",
    "闪": "dodge",
    "桃": "peach",
    "酒": "wine",
    "白银狮子": "armor_silver_lion",
    "藤甲": "armor_vine",
    "八卦阵": "armor_bagua",
    "仁王盾": "armor_renwang",
    "骅骝": "horse_def_huailiu",
    "绝影": "horse_def_jueying",
    "的卢": "horse_def_dilu",
    "爪黄飞电": "horse_def_zhaohuangfeidian",
    "赤兔": "horse_off_chitu",
    "大宛": "horse_off_dawan",
    "紫骍": "horse_off_zixing",
    "朱雀羽扇": "weapon_zhuque_fan",
    "麒麟弓": "weapon_qilin_bow",
    "方天画戟": "weapon_fangtian_huaji",
    "古锭刀": "weapon_guding_dao",
    "青龙偃月刀": "weapon_qinglong_yanyuedao",
    "雌雄双股剑": "weapon_cixiong_shuanggujian",
    "贯石斧": "weapon_guanshi_fu",
    "寒冰剑": "weapon_hanbing_jian",
    "丈八蛇矛": "weapon_zhangba_shemao",
    "青釭剑": "weapon_qinggang_jian",
    "诸葛连弩": "weapon_zhuge_lianu",
    "铁索连环": "trick_tiesuo",
    "兵粮寸断": "trick_bingliang",
    "火攻": "trick_huogong",
    "乐不思蜀": "trick_lebu",
    "借刀杀人": "trick_jiedao",
    "无懈可击": "trick_wuxie",
    "桃园结义": "trick_taoyuan",
    "闪电": "trick_shandian",
    "万箭齐发": "trick_wanjian",
    "南蛮入侵": "trick_nanman",
    "决斗": "trick_juedou",
    "无中生有": "trick_wuzhongshengyou",
    "五谷丰登": "trick_wugu",
    "过河拆桥": "trick_guohe",
    "顺手牵羊": "trick_shunshou",
}

SUIT_SYMBOL = {"♠": "SPADE", "♥": "HEART", "♣": "CLUB", "♦": "DIAMOND"}
SUIT_COL = {"SPADE": 6, "HEART": 7, "CLUB": 8, "DIAMOND": 9}
TYPE_MAP = {
    "基本牌": "BASIC",
    "武器": "WEAPON",
    "防具": "ARMOR",
    "坐骑（+1）": "HORSE_DEFENSIVE",
    "坐骑（-1）": "HORSE_OFFENSIVE",
}
DELAYED_TRICKS = {"兵粮寸断", "乐不思蜀", "闪电"}
INSTANCE_RE = re.compile(r"([♠♥♣♦])(10|[2-9AJQK])(\*?)")


def parse_instances(text: str) -> list[dict]:
    """解析『已录花色点数明细』列，如 ♠4、♠5、♣8*"""
    out = []
    for m in INSTANCE_RE.finditer(text or ""):
        suit, rank, star = m.group(1), m.group(2), m.group(3)
        item = {"suit": SUIT_SYMBOL[suit], "rank": rank}
        if star:
            item["note"] = "本工作簿标注 *：依官方牌表补录，待游戏内截图复核"
        out.append(item)
    return out


def parse_attack_range(desc: str, card_type: str):
    if card_type != "WEAPON":
        return None
    m = re.search(r"攻击范围\s*(\d+)", desc)
    if not m:
        raise ValueError(f"武器缺少攻击范围：{desc[:40]}")
    return int(m.group(1))


def guess_type(name: str, raw_type: str) -> str:
    if raw_type in TYPE_MAP:
        return TYPE_MAP[raw_type]
    if raw_type == "锦囊牌":
        return "DELAYED_TRICK" if name in DELAYED_TRICKS else "TRICK"
    raise ValueError(f"未知类型：{name} / {raw_type}")


def main() -> int:
    wb = openpyxl.load_workbook(XLSX, data_only=True)
    ws = wb["牌库清单"]
    cards: list[dict] = []
    unparsed: list[int] = []

    for r in range(1, ws.max_row + 1):
        idx = ws.cell(r, 1).value
        if not isinstance(idx, int):
            continue
        try:
            name = str(ws.cell(r, 2).value).strip()
            desc = str(ws.cell(r, 3).value).strip()
            raw_type = str(ws.cell(r, 4).value).strip()
            total = int(ws.cell(r, 5).value)
            suit_counts = {}
            for suit, col in SUIT_COL.items():
                v = ws.cell(r, col).value
                suit_counts[suit] = int(v) if isinstance(v, (int, float)) else 0
            if sum(suit_counts.values()) != total:
                raise ValueError(
                    f"{name}: 四色合计 {sum(suit_counts.values())} != 总数量 {total}"
                )
            card_type = guess_type(name, raw_type)
            cards.append({
                "card_def_id": CARD_IDS[name],
                "name": name,
                "card_type": card_type,
                "subtype": raw_type,
                "official_text": desc,
                "total_count": total,
                "suit_counts": suit_counts,
                "suits_present": [s for s, c in suit_counts.items() if c > 0],
                "attack_range": parse_attack_range(desc, card_type),
                "recorded_instances": parse_instances(ws.cell(r, 10).value),
                "source_row": r,
                "verification": (str(ws.cell(r, 11).value).strip()
                                 if ws.cell(r, 11).value is not None else ""),
            })
        except Exception as exc:  # noqa: BLE001 - 必须记录而不丢弃
            unparsed.append(idx)
            print(f"[PARSE-FAIL] row={r} idx={idx} err={exc}", file=sys.stderr)

    if unparsed:
        print(f"ERROR: {len(unparsed)} 行解析失败：{unparsed}", file=sys.stderr)
        return 2

    total_cards = sum(c["total_count"] for c in cards)
    if total_cards != 160:
        print(f"ERROR: 牌堆总数 {total_cards} != 160", file=sys.stderr)
        return 3

    notes = [
        "全牌库共 160 张、四色各 40 张。",
        "同花色同点数允许存在多张不同牌（如 ♠A 同时有古锭刀与闪电），并非 52 张扑克。",
        "火杀实际 5 张（网格界面写 6 系描述错误，已经内记牌器与四色各 40 实证）。",
        "闪只有红桃、方块两色。",
        "数据以游戏内截图为最高权威。",
        "detail 中带 * 的条目在 recorded_instances[].note 保留待复核说明。",
    ]

    payload = {
        "schema_version": SCHEMA_VERSION,
        "generator": {
            "tool": "tools/extract_cards.py",
            "source_file": "data/source/gold-card-library.xlsx",
            "source_hash": hashlib.sha256(XLSX.read_bytes()).hexdigest(),
            "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
            "content_hash": "",
        },
        "notes": notes,
        "cards": cards,
    }
    canonical = json.dumps(
        {"notes": payload["notes"], "cards": cards},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    payload["generator"]["content_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    basics = sum(c["total_count"] for c in cards if c["card_type"] == "BASIC")
    equip = sum(c["total_count"] for c in cards if c["card_type"].startswith(("WEAPON", "ARMOR", "HORSE")))
    tricks = sum(c["total_count"] for c in cards if c["card_type"] in ("TRICK", "DELAYED_TRICK"))
    print(f"OK cards={len(cards)} total={total_cards} "
          f"(basic={basics} equip={equip} trick={tricks}) -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
