-- 新月杀 ltk headless 探针 stage: dump-model
-- 在 ltk 世界模型加载成功后，从运行时（Engine）导出权威 JSON 清单：
--   角色(generals) / 技能(skills) / 触发事件(events) / 卡牌类型(all_card_types) / 实体牌(cards) / 描述(translation)
-- 由 run_ltk.mjs 在 room-run 之后 doString；JSON 字符串通过 __writeHostFile 写盘。

local out = {
  meta = {
    generator = "脚本/freekill_probe/dump_ltk_model.lua",
    lua_version = _VERSION,
    source = "研究资料/FreeKillCore (GPL-3.0-or-later)",
    dumped_at_epoch_ms = __nowMs(),
    using_new_core = UsingNewCore or false,
  },
  packages = {},
  generals = {},
  skills = {},
  events = {},
  card_types = {},
  cards = {},
  enums = {},
}

local function sortedKeys(t, cmp)
  local ks = {}
  for k in pairs(t) do ks[#ks + 1] = k end
  table.sort(ks, cmp or function(a, b) return tostring(a) < tostring(b) end)
  return ks
end

local function translate(key)
  local ok, v = pcall(function() return Fk:translate(key) end)
  if ok and type(v) == "string" then return v end
  return nil
end

local function describe(name)
  local ok, v = pcall(function() return Fk:getDescription(name) end)
  if ok and type(v) == "string" and v ~= ":" .. name then return v end
  return nil
end

-- 事件类 -> fk 常量名（如 fk.CardUsing -> "CardUsing"）
local event_key = {}
for k, v in pairs(fk) do
  if type(v) == "table" and type(v.name) == "string" and v.name:find("^fk%.") then
    event_key[v] = k
  end
end

---@param skill Skill
local function dumpSkill(sk)
  local e = {
    name = sk.name,
    class = sk.class and sk.class.name or nil,
    package = sk.package and sk.package.name or nil,
    visible = sk.visible,
    frequency = sk.frequency,
    tags = {},
    description = translate(":" .. sk.name),
    description_full = describe(sk.name),
    name_i18n = translate(sk.name),
    related_skills = {},
    effects = {},
    ai = {},
  }
  if sk.tag then
    for _, t in ipairs(sk.tag) do e.tags[#e.tags + 1] = tostring(t) end
  end
  for _, rs in ipairs(sk.related_skills or {}) do e.related_skills[#e.related_skills + 1] = rs.name end
  -- 触发时机（trigger skill）
  if sk.event ~= nil then
    e.event = tostring(sk.event)
    e.event_key = event_key[sk.event] or tostring(sk.event)
    e.priority = sk.priority
  end
  -- 可用技的通用字段
  for _, k in ipairs { "target_num", "min_target_num", "max_target_num", "card_num",
    "min_card_num", "max_card_num", "distance_limit", "times", "is_delay_effect",
    "main_skill", "attached_skill_name", "expand_pile" } do
    local v = sk[k]
    if type(v) == "string" or type(v) == "number" or type(v) == "boolean" then e[k] = v end
  end
  if sk.max_use_time then
    e.max_use_time = {}
    for i, v in ipairs(sk.max_use_time) do
      if v ~= nil then e.max_use_time[i] = (type(v) == "number") and v or tostring(v) end
    end
  end
  -- addEffect 注册的子效果（SkillSkeleton.effects / Skill.effects）
  local effects = sk.effects or (sk.skeleton and sk.skeleton.effects)
  if effects then
    for _, eff in ipairs(effects) do
      local ev = eff.event
      e.effects[#e.effects + 1] = {
        event = ev and (event_key[ev] or tostring(ev)) or nil,
        class = eff.class and eff.class.name or nil,
        priority = eff.priority,
        has_can_trigger = type(eff.can_trigger) == "function",
        has_on_use = type(eff.on_use) == "function",
        has_on_cost = type(eff.onCost) == "function",
      }
    end
  end
  -- AI 注册
  for _, key in ipairs { "ai_list", "ai_specs", "ai" } do
    if type(sk[key]) == "table" and #sk[key] > 0 then
      e.ai.registered = #sk[key]
      break
    end
  end
  return e
end

---@param g General
local function dumpGeneral(g)
  local e = {
    name = g.name,
    name_i18n = translate(g.name),
    true_name = g.trueName,
    kingdom = g.kingdom,
    hp = g.hp,
    max_hp = g.maxHp,
    gender = g.gender,
    package = g.package and g.package.name or nil,
    skills = {},
    other_skills = {},
    related_skills = {},
    all_skills = {},
    endnote = translate(g.endnote),
  }
  for _, sk in ipairs(g.skills or {}) do e.skills[#e.skills + 1] = (type(sk) == "string") and sk or sk.name end
  for _, sk in ipairs(g.other_skills or {}) do e.other_skills[#e.other_skills + 1] = (type(sk) == "string") and sk or sk.name end
  for _, sk in ipairs(g.related_skills or {}) do e.related_skills[#e.related_skills + 1] = (type(sk) == "string") and sk or sk.name end
  for _, pair in ipairs(g.all_skills or {}) do
    local nm = type(pair) == "table" and (type(pair[1]) == "string" and pair[1] or pair[1] and pair[1].name) or pair
    if nm then e.all_skills[#e.all_skills + 1] = nm end
  end
  return e
end

-- 包
for _, name in ipairs(sortedKeys(Fk.packages)) do
  local pack = Fk.packages[name]
  out.packages[#out.packages + 1] = {
    name = name,
    type = tostring(pack.type),
    generals = #(pack.generals or {}),
    skills = #(pack.skill_skels or {}),
    cards = #(pack.cards or {}),
  }
end

-- 全局触发事件（fk.X 为事件类，由 ltk/core/events/* 与 server/system_enum 注入）
do
  local seen = {}
  for k, v in pairs(fk) do
    if type(v) == "table" and type(v.name) == "string" and v.name:find("^fk%.") then
      if not seen[k] then
        seen[k] = true
        out.events[#out.events + 1] = { key = k, class = v.name }
      end
    end
  end
  table.sort(out.events, function(a, b) return a.key < b.key end)
end

-- 数值枚举（花色/牌类/区域/技能频度等），供本项目 IR 映射
do
  print("[dump] _G=" .. tostring(_G) .. " Card=" .. tostring(Card) .. " Card.Spade=" .. tostring(Card and Card.Spade))
  local spec = {
    Card = { "Spade", "Club", "Heart", "Diamond", "NoSuit", "Black", "Red", "NoColor",
      "TypeBasic", "TypeTrick", "TypeEquip",
      "SubtypeNone", "SubtypeDelayedTrick", "SubtypeWeapon", "SubtypeArmor",
      "SubtypeDefensiveRide", "SubtypeOffensiveRide", "SubtypeTreasure",
      "Unknown", "PlayerHand", "PlayerEquip", "PlayerJudge", "PlayerSpecial",
      "Processing", "DrawPile", "DiscardPile", "Void" },
    Player = { "RoundStart", "Start", "Judge", "Draw", "Play", "Discard", "Finish",
      "NotActive", "PhaseNone", "Hand", "Equip", "Special",
      "HistoryPhase", "HistoryTurn", "HistoryRound", "HistoryGame" },
    Skill = { "NotFrequent", "Lord", "Compulsory", "Limited", "Wake", "Switch", "Quest",
      "Permanent", "MainPlace", "DeputyPlace", "Hidden", "AttachedKingdom", "Charge",
      "Family", "Combo", "Rhyme", "Force", "Spirited", "Ambition", "GrowUp" },
  }
  for tn, keys in pairs(spec) do
    local t = rawget(_G, tn) or _G[tn]
    local e = {}
    if type(t) == "table" then
      for _, k in ipairs(keys) do
        local v = t[k]
        if type(v) == "number" or type(v) == "string" then e[k] = v end
      end
    end
    out.enums[tn] = e
  end
end

-- 技能
for _, name in ipairs(sortedKeys(Fk.skills)) do
  out.skills[#out.skills + 1] = dumpSkill(Fk.skills[name])
end

-- 角色
for _, name in ipairs(sortedKeys(Fk.generals)) do
  out.generals[#out.generals + 1] = dumpGeneral(Fk.generals[name])
end

-- 卡牌类型（名称->样板牌）
for _, name in ipairs(sortedKeys(Fk.all_card_types)) do
  local c = Fk.all_card_types[name]
  local entry = {
    name = name,
    name_i18n = translate(c.name),
    type = c.type,
    sub_type = c.sub_type,
    skill_name = c.skill and c.skill.name or nil,
    skill_class = c.skill and c.skill.class and c.skill.class.name or nil,
    description = describe(c.skill and c.skill.name or name) or translate(":" .. (c.skill and c.skill.name or name)),
    attack_range = c.attack_range,
    effects = {},
  }
  local effects = c.skill and (c.skill.effects or (c.skill.skeleton and c.skill.skeleton.effects))
  if effects then
    for _, eff in ipairs(effects) do
      local ev = eff.event
      entry.effects[#entry.effects + 1] = {
        event = ev and (event_key[ev] or tostring(ev)) or nil,
        class = eff.class and eff.class.name or nil,
        priority = eff.priority,
        has_can_trigger = type(eff.can_trigger) == "function",
        has_on_use = type(eff.on_use) == "function",
      }
    end
  end
  out.card_types[#out.card_types + 1] = entry
end

-- 实体牌（160 张副本，即标准牌堆 spec；不含 id 由服务端启动时分配，这里用序号）
table.sort(Fk.cards or {}, function(a, b) return tostring(a.name) < tostring(b.name) end)
for i, c in ipairs(Fk.cards or {}) do
  out.cards[#out.cards + 1] = {
    idx = i,
    name = c.name,
    name_i18n = translate(c.name),
    suit = c.suit,
    number = c.number,
    package = c.package and c.package.name or nil,
    skill_name = c.skill and c.skill.name or nil,
  }
end

local ok, encoded = pcall(json.encode, out)
if not ok then
  print("[dump] json.encode FAIL: " .. tostring(encoded))
  return "FAIL"
end
__writeHostFile("脚本/freekill_probe/out/ltk_model_manifest.json", encoded)
print(string.format("[dump] wrote manifest: packages=%d generals=%d skills=%d events=%d card_types=%d cards=%d bytes=%d",
  #out.packages, #out.generals, #out.skills, #out.events, #out.card_types, #out.cards, #encoded))
return "OK"
