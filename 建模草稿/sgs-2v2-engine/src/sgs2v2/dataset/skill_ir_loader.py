"""§7 / §16 Skill IR Loader：技能名 → 可执行 Executable IR / UNSUPPORTED。

严格约束（§16 / §17 / §25）：
    - 只允许 Executable IR 进入 active_skill_ir；Unsupported 技能不得被当作可执行动作。
    - 技能名 → skill_id 的锚定完全交给 Registry，禁止按名字猜测语义（§25）。
    - 同名技能存在多版本时，逐个尝试编译；仅当存在 PARSED 版本才判定 EXECUTABLE，
      否则整体判 UNSUPPORTED（禁止挑一个「看起来像」的版本静默继续）。

本模块只做「技能名 → IR 引用」，不做决策点判定与样本组装。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

STATUS_EXECUTABLE = "EXECUTABLE"
STATUS_UNSUPPORTED = "UNSUPPORTED"
STATUS_NOT_FOUND = "NOT_FOUND"


@dataclass
class SkillIRRef:
    skill_name: str
    skill_id: Optional[str]
    status: str
    ir: Optional[dict] = None
    reason: Optional[str] = None
    candidates: List[str] = field(default_factory=list)

    @property
    def executable(self) -> bool:
        return self.status == STATUS_EXECUTABLE

    def to_dict(self) -> dict:
        d: dict = {
            "skill_name": self.skill_name,
            "skill_id": self.skill_id,
            "status": self.status,
        }
        if self.ir is not None:
            d["ir"] = self.ir
        if self.reason:
            d["reason"] = self.reason
        if self.candidates:
            d["candidates"] = self.candidates
        return d


class SkillIRLoader:
    """技能名 → Executable IR 的解析器（带缓存）。"""

    def __init__(self, registry=None) -> None:
        if registry is None:
            from ..registry import Registry
            registry = Registry()
        self.registry = registry
        self._cache: Dict[str, SkillIRRef] = {}

    def resolve(self, skill_name: str) -> SkillIRRef:
        if skill_name not in self._cache:
            self._cache[skill_name] = self._resolve_uncached(skill_name)
        return self._cache[skill_name]

    def _resolve_uncached(self, skill_name: str) -> SkillIRRef:
        from ..skill_ir import parse_skill

        hits = self.registry.skill_by_name.get(skill_name, [])
        if not hits:
            return SkillIRRef(
                skill_name, None, STATUS_NOT_FOUND,
                reason=f"技能名 {skill_name!r} 未在技能表中命中；禁止推测（§25）",
            )
        candidates = [h["skill_id"] for h in hits]
        notes: List[str] = []
        for s in hits:
            try:
                res = parse_skill(s["skill_id"], s["text"],
                                  skill_name=s.get("name"), registry=self.registry)
            except Exception as exc:  # pragma: no cover - 防御性
                notes.append(f"{s['skill_id']} 编译异常：{exc}")
                continue
            if res.status == "PARSED" and res.ir is not None:
                return SkillIRRef(skill_name, s["skill_id"], STATUS_EXECUTABLE,
                                  ir=res.ir, candidates=candidates)
            if res.unsupported is not None:
                notes.append(f"{s['skill_id']}: {res.unsupported.reason}")
            elif res.error is not None:
                notes.append(f"{s['skill_id']}: {res.error.render()}")
            else:
                notes.append(f"{s['skill_id']}: UNSUPPORTED")
        return SkillIRRef(
            skill_name, candidates[0], STATUS_UNSUPPORTED,
            reason="；".join(notes) or "未通过 Executable IR 判定（§24.2）",
            candidates=candidates,
        )

    def resolve_general(self, general_name: str) -> Optional[dict]:
        """武将名 → 武将条目；命中 0 或多个版本时返回 None（禁止猜测，§25）。"""
        try:
            return self.registry.resolve_general_by_name(general_name)
        except Exception:
            return None
