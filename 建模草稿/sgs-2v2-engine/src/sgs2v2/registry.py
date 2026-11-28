# -*- coding: utf-8 -*-
"""静态注册表：牌库、武将、技能模板的加载与跨表引用校验。

对应开发文档 §11（版本化规则）与 §25（引用不完整必须报错，禁止填默认值继续跑）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

AXES = ("SPADE", "HEART", "CLUB", "DIAMOND")
PHASES = ("PREPARE", "JUDGE", "DRAW", "PLAY", "DISCARD", "FINISH")


class RegistryError(RuntimeError):
    """注册表构造阶段的致命错误。对应 §25『必须停止』。"""


@dataclass(frozen=True)
class RegistryIssue:
    level: str  # ERROR / WARN
    where: str
    message: str

    def __str__(self) -> str:  # pragma: no cover - 展示用
        return f"[{self.level}] {self.where}: {self.message}"


class Registry:
    """全部静态事实的唯一入口。构造时即做引用完整性校验。"""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else DATA
        self.cards: list[dict[str, Any]] = []
        self.generals: list[dict[str, Any]] = []
        self.skills: list[dict[str, Any]] = []
        self.issues: list[RegistryIssue] = []
        self._load()
        self._validate()

    # ---------------------------------------------------------------- load
    def _read(self, rel: str) -> dict[str, Any]:
        p = self.data_dir / rel
        if not p.exists():
            raise RegistryError(
                f"缺少数据文件 {p}。请先运行 tools/extract_cards.py 与 tools/extract_generals.py（§25）"
            )
        return json.loads(p.read_text(encoding="utf-8"))

    def _load(self) -> None:
        self.cards = self._read("卡牌数据/cards.json")["cards"]
        self.generals = self._read("武将统计/generals.json")["generals"]
        self.skills = self._read("skill_ir/skill_templates.json")["skills"]

        self.card_by_id = {c["card_def_id"]: c for c in self.cards}
        self.card_by_name = {c["name"]: c for c in self.cards}
        self.general_by_id = {g["general_id"]: g for g in self.generals}
        self.skill_by_id = {s["skill_id"]: s for s in self.skills}
        self.skill_by_name: dict[str, list[dict[str, Any]]] = {}
        for s in self.skills:
            self.skill_by_name.setdefault(s["name"], []).append(s)
        self.generals_by_name: dict[str, list[dict[str, Any]]] = {}
        for g in self.generals:
            self.generals_by_name.setdefault(g["name"], []).append(g)

    # ------------------------------------------------------------ validate
    def _err(self, where: str, msg: str) -> None:
        self.issues.append(RegistryIssue("ERROR", where, msg))

    def _warn(self, where: str, msg: str) -> None:
        self.issues.append(RegistryIssue("WARN", where, msg))

    def _validate(self) -> None:
        # 牌库
        if len(self.card_by_id) != len(self.cards):
            self._err("cards", "card_def_id 存在重复")
        total = 0
        for c in self.cards:
            total += c["total_count"]
            if c["total_count"] != sum(c["suit_counts"].values()):
                self._err(f"card:{c['card_def_id']}",
                          f"total_count {c['total_count']} != 四色合计 {sum(c['suit_counts'].values())}")
        if total != 160:
            self._err("cards", f"牌堆总数 {total} != 160")
        if sum(c["total_count"] for c in self.cards if c["card_type"] == "BASIC") != 85:
            self._err("cards", "基本牌总数应为 85（杀44 + 闪24 + 桃12 + 酒5）")
        for name in ("杀", "闪", "桃", "酒", "火杀", "雷杀"):
            if name not in self.card_by_name:
                self._err("cards", f"缺少关键牌 {name}")

        # 武将
        if len(self.general_by_id) != len(self.generals):
            self._err("generals", "general_id 存在重复")
        for g in self.generals:
            if g["initial_hp"] > g["base_max_hp"]:
                self._err(f"general:{g['general_id']}",
                          f"initial_hp {g['initial_hp']} > base_max_hp {g['base_max_hp']}")
            for sid in g["native_skills"]:
                if sid not in self.skill_by_id:
                    self._err(f"general:{g['general_id']}", f"native_skills 引用未定义技能 {sid}")

        # 技能
        if len(self.skill_by_id) != len(self.skills):
            self._err("skills", "skill_id 存在重复")
        for s in self.skills:
            if s["source_general"] not in self.general_by_id:
                self._err(f"skill:{s['skill_id']}", "source_general 未定义")
            if not s["text"].strip():
                self._err(f"skill:{s['skill_id']}", "技能原文为空")
            if s["ir_status"] not in ("PARSED", "UNSUPPORTED", "NOT_ATTEMPTED"):
                self._err(f"skill:{s['skill_id']}", f"非法 ir_status {s['ir_status']}")

    # ------------------------------------------------------------ helpers
    @property
    def errors(self) -> list[RegistryIssue]:
        return [i for i in self.issues if i.level == "ERROR"]

    @property
    def warnings(self) -> list[RegistryIssue]:
        return [i for i in self.issues if i.level == "WARN"]

    def require_general(self, general_id: str) -> dict[str, Any]:
        g = self.general_by_id.get(general_id)
        if g is None:
            raise RegistryError(
                f"未定义的 general_id={general_id!r}；性别/势力/体力不得推测，必须补数据（§25/§30）"
            )
        return g

    def require_skill(self, skill_id: str) -> dict[str, Any]:
        s = self.skill_by_id.get(skill_id)
        if s is None:
            raise RegistryError(f"未定义的 skill_id={skill_id!r}（§25）")
        return s

    def require_card(self, card_def_id: str) -> dict[str, Any]:
        c = self.card_by_id.get(card_def_id)
        if c is None:
            raise RegistryError(f"未定义的 card_def_id={card_def_id!r}（§25）")
        return c

    def resolve_general_by_name(self, name: str) -> dict[str, Any]:
        """按手册原名锚定武将。同名多版本时禁止猜测，必须由调用方给出唯一名。"""
        hits = self.generals_by_name.get(name, [])
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise RegistryError(f"名称 {name!r} 未在手册中命中任何条目；禁止推测（§30）")
        raise RegistryError(
            f"名称 {name!r} 命中 {len(hits)} 个版本，必须显式给出唯一名（如『界关羽』）："
            f"{[h['general_id'] for h in hits]}"
        )

    def summary(self) -> dict[str, Any]:
        return {
            "cards": len(self.cards),
            "card_physical_total": sum(c["total_count"] for c in self.cards),
            "generals": len(self.generals),
            "skills": len(self.skills),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
        }
