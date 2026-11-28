"""把影子对局 live 引擎日志清理成可读叙事（临时展示用）。"""
import json, re, sys
from pathlib import Path

ROOT = Path(r"D:\sgs")
SKILL_ZH = {"leiji": "雷击", "#eight_diagram_skill": "八卦阵", "luoyi": "裸衣",
            "jizhi": "集智", "qiangxi": "强袭", "wushuang": "无双", "buqu": "不屈"}
RE_DUMP = re.compile(r"\{'_skillName'|class': \{|'__declaredMethods'")
RE_SKILL = re.compile(r"^\[SIM\] (\d号位·[^ ]+) 发动【([^】]+)】（费用=(.*?)；目标=(.*?)；结果=(.*?)；证据帧=\d+）$")
RE_USE = re.compile(r"^\[SIM\] (\d号位·[^ ]+) 使用【([^】]+)】目标=\[([\d, ]+)\]$")
RE_DMG = re.compile(r"^\[SIM\] (\d号位·[^ ]+) 受到(\d)点normal_damage伤害（来源=\[([\d, ]+)\]；证据帧=\d+）$")

def load_equip_names():
    data = json.loads((ROOT / "卡牌数据" / "golden_2v2.json").read_text(encoding="utf-8"))
    names = set()
    for card in data.get("cards") or []:
        t = card.get("card_type") or ""
        if t in ("武器", "防具") or t.startswith("坐骑"):
            names.add(card.get("display_name"))
    return names

EQUIP = load_equip_names()
EQUIP_EXTRA = {"烂银甲", "白银狮子", "明光铠", "护心镜", "紫金冠", "藤甲", "仁王盾"}
EQUIP_SUFFIX = ("甲", "盾", "剑", "刀", "矛", "弓", "扇", "铠", "驹", "骅骝", "飞电", "绝影", "的卢", "赤兔")
RESPONSE = {"闪", "无懈可击"}

def _targets(text):
    return [n for n in text.split(",") if n.strip()]

def clean_line(line):
    line = line.rstrip()
    if not line:
        return None
    if line.startswith("#"):
        return line
    if "[CORRECTED]" in line or "SIM_CORRECTION" in line:
        return None
    if RE_DUMP.search(line) or "#InitialJudge" in line or "#JudgeResult" in line:
        return None
    clock, body = "", line
    m = re.match(r"^(\d\d:\d\d:\d\d) (.*)$", line)
    if m:
        clock, body = m.group(1) + " ", m.group(2)
    m = RE_SKILL.match(body)
    if m:
        who, skill, _cost, target, result = m.groups()
        out = f"{clock}{who} 发动【{skill}】"
        nums = re.findall(r"\d", target)
        if nums:
            out += "，目标 " + "、".join(f"{n}号位" for n in nums)
        if result and result != "—":
            out += "：" + result.replace("normal_damage", "普通").replace("(来源 ", "（来源 ").replace(")", "）")
        return out
    m = RE_USE.match(body)
    if m:
        who, card, nums = m.groups()
        nums = _targets(nums)
        if card in EQUIP or card in EQUIP_EXTRA or card.endswith(EQUIP_SUFFIX):
            return f"{clock}{who} 装备【{card}】"
        if card in RESPONSE:
            return f"{clock}{who} 打出【{card}】"
        if nums:
            return f"{clock}{who} 使用【{card}】→ " + "、".join(f"{n.strip()}号位" for n in nums)
        return f"{clock}{who} 使用【{card}】"
    m = RE_DMG.match(body)
    if m:
        who, amount, nums = m.groups()
        src = "、".join(f"{n.strip()}号位" for n in nums.split(",") if n.strip())
        return f"{clock}{who} 受到{amount}点普通伤害（来源 {src}）"
    m = re.match(r"^\[SIM\] (.+?) #ChainStateChange chained$", body)
    if m:
        return f"{clock}{m.group(1)} 进入连环状态"
    m = re.match(r"^\[SIM\] (.+?) #StartJudgeReason (\S+)$", body)
    if m:
        return f"{clock}{m.group(1)} 判定（{SKILL_ZH.get(m.group(2), m.group(2))}）"
    m = re.match(r"^\[SIM\] (.+?) #ShowHPAndMaxHP (\d+)$", body)
    if m:
        return f"{clock}{m.group(1)} 体力 {m.group(2)}"
    body = body.replace("[SIM] ", "")
    if body.startswith("[CONFIRMED] "):
        txt = re.sub(r"（目标=([^；]*)；落位=[^；]*；证据帧=\d+）", r"（目标=\1）", body)
        return f"{clock}{txt}"
    if body.startswith("[PENDING] "):
        return f"{clock}{re.sub(r'；证据帧=\d+）', '）', body)}"
    return f"{clock}{body}"

def main():
    src = Path(sys.argv[1]); out = None
    if "--out" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--out") + 1])
    lines = src.read_text(encoding="utf-8", errors="replace").splitlines()
    cleaned, prev = [], None
    for line in lines:
        c = clean_line(line)
        if not c or c == prev:
            continue
        cleaned.append(c); prev = c
    # 去重：识别确认行 + 模拟器同一动作行（同座位同牌）只留确认行
    dedup = []
    for line in cleaned:
        m = re.match(r"^(\d\d:\d\d:\d\d) (\d号位·\S+) 打出【([^】]+)】$", line)
        if m and any(re.match(rf"^\d\d:\d\d:\d\d " + re.escape(m.group(2)) + rf" 出牌【{re.escape(m.group(3))}】", prev_line)
                           for prev_line in dedup[-3:]):
            continue
        dedup.append(line)
    cleaned = dedup
    if out:
        out.write_text("\n".join(cleaned) + "\n", encoding="utf-8")
        print(f"已写入 {out}（{len(cleaned)} 行，源 {len(lines)} 行）")
    print("\n".join(cleaned[:80]))

if __name__ == "__main__":
    main()
