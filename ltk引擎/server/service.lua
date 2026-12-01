-- ltk 2v2 离线裁判服务（Lua 侧）
-- 由 ltk_service.mjs 在 wasmoon + preamble shim 之后 doString 本文件。
-- 依赖：preamble.lua 已提供 fk.*/FileIO/require/dofile 与核心树加载能力；
--       调用方已 dofile "lua/freekill.lua" + dofile "lua/server/scheduler.lua"。
--
-- 约定：Node 通过全局 __SVC_IN（JSON 字符串）传参，调用 __svc_dispatch() 返回 JSON 字符串。
-- 上游只读；本文件不修改 研究资料/ 之外任何东西。

local Room = require "ltk.server.room"

-- C++ 枚举
fk.Player_Invalid = 0
fk.Player_Online = 1
fk.Player_Trust = 2
fk.Player_Run = 3
fk.Player_Leave = 4
fk.Player_Robot = 5
fk.Player_Offline = 6

local SVC = {
  match = nil,
  players = {},      -- seat(1..4) -> fake cpp player
  room = nil,
  fake_room = nil,
  log = {},
  seq = 0,
  boundary = false,
  setup_done = false,
  config = {},
}
-- 保存原始全局方法（每局结束后恢复）
SVC.original_get_all_card_ids = Fk.getAllCardIds
SVC.original_get_generals_randomly = Fk.getGeneralsRandomly
SVC.original_prepare_draw_pile = GameLogic.prepareDrawPile

-- ============ 确定性选将池 ============
-- Lua 5.4 的字符串哈希种子每个 lua_State 随机（抵抗 hash DoS），因此 pairs(Fk.generals) 的
-- 遍历顺序跨进程不同。上游 Engine:getGeneralsRandomly / Engine:getAllGenerals 都直接 pairs 遍历，
-- 即便 math.randomseed / room:randomseed 相同，同 seed 的两个进程选将结果也会不同
-- （实测 run_checks 的 determinism digest 因此不稳定）。这里以 name 排序的固定顺序构建候选池，
-- 再用房间 RNG 抽取，从而与进程无关地复现。上游文件只读，故以覆盖函数的方式实现。
local function deterministic_general_pool(self)
  local names = {}
  for name in pairs(self.generals) do names[#names + 1] = name end
  table.sort(names)
  local pool = {}
  for _, name in ipairs(names) do
    local g = self.generals[name]
    if g and self:canUseGeneral(g.name) then pool[#pool + 1] = g end
  end
  return pool
end

local function deterministic_get_generals_randomly(self, num, generalPool, except, filter, includeSameName)
  -- 显式指定将池模式（new_match 的 generals 参数）：原样返回指定武将
  if SVC.pending_generals and #SVC.pending_generals > 0 then
    local generals = SVC.pending_generals
    local ret = {}
    for i = 1, (num or #generals) do
      local gid = generals[((i - 1) % #generals) + 1]
      ret[i] = self.generals[gid] or self.generals[generals[1]]
    end
    return ret
  end
  if filter then assert(type(filter) == "function") end

  -- 候选池定序：调用方给数组则保持数组顺序；给 map 则按键排序；缺省用 name 排序的全将池
  local ordered = {}
  if generalPool then
    local isArray, count = true, 0
    for k in pairs(generalPool) do
      count = count + 1
      if type(k) ~= "number" then isArray = false end
    end
    if isArray then
      for i = 1, count do ordered[#ordered + 1] = generalPool[i] end
    else
      local keys = {}
      for k in pairs(generalPool) do keys[#keys + 1] = k end
      table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
      for _, k in ipairs(keys) do ordered[#ordered + 1] = generalPool[k] end
    end
  else
    ordered = deterministic_general_pool(self)
  end

  local excluded = table.simpleClone(except or {})
  local test_pkg = self.packages["test_p_0"]
  if test_pkg then
    for _, g in ipairs(test_pkg.generals) do table.insert(excluded, g.name) end
  end
  local available = {}
  local seen = {}
  for _, general in ipairs(ordered) do
    if not table.contains(excluded, general.name) and not (filter and filter(general)) then
      if not (general.hidden or general.total_hidden) then
        if includeSameName or not seen[general.trueName] then
          available[#available + 1] = general
          if not includeSameName then seen[general.trueName] = true end
        end
      end
    end
  end
  if #available < num then return {} end
  if RoomInstance then return RoomInstance:tableRandomPick(available, num) end
  return table.random(available, num)
end
Fk.getGeneralsRandomly = deterministic_get_generals_randomly

-- 日志数据的紧凑化函数（定义在 safe_json 之后，此处先声明以供 log_event 捕获）
local compact_log_data

local function log_event(kind, command, seat, data)
  SVC.seq = SVC.seq + 1
  if #SVC.log < 4000 then
    SVC.log[#SVC.log + 1] = {
      seq = SVC.seq, kind = kind, command = command, seat = seat,
      -- 原始 data 可能是引用整张房间/玩家对象图的大表（深度 5 单条可达几十 KB，整局 38MB），
      -- 日志只用于人工排查/事件序列复现，统一截断为浅层摘要
      data = compact_log_data and compact_log_data(data) or nil,
    }
  end
end

-- 通用可 JSON 化（cbor 解码后的对象可能含类实例/函数）
-- function/userdata 的 tostring 带 wasm 地址（如 "function: 0x7da378"），同一进程重开一局
-- 地址会变，会让 digest/日志不可复现；这里统一替换为固定占位串。
-- max_depth：可选的递归深度上限（默认 5）。日志数据对象可能引用整个房间/玩家图，
-- 深度 5 时单条 notify 数据能膨胀到几十 KB，日志体量不可接受，日志侧用更小的上限。
local function sanitize(v, depth, max_depth)
  depth = depth or 0
  local cap = max_depth or 5
  local t = type(v)
  if t == "nil" then return nil end
  if t == "boolean" or t == "number" or t == "string" then return v end
  if t == "function" then return "<function>" end
  if t == "userdata" or t == "thread" then return "<" .. t .. ">" end
  if t ~= "table" then return tostring(v) end
  if depth > cap then return "<depth>" end
  local out = {}
  for k, x in pairs(v) do
    local kk = (type(k) == "string" or type(k) == "number") and k or tostring(k)
    local ok, val = pcall(sanitize, x, depth + 1, cap)
    if ok then out[kk] = val end
  end
  return out
end

-- ============ 确定性 JSON 编码 ============
-- rxi/json 编码对象时用 pairs 遍历键；Lua 5.4 每个 lua_State 的字符串哈希种子不同，跨进程
-- 同 seed 的两个对局 JSON 键顺序会不同 → digest 不可复现。这里自实现标准 JSON 编码：
-- 对象键排序（数字键按数值在前、字符串键按字典序），数组保持原顺序，检测循环引用。
local function json_is_array(t)
  local n = #t
  local count = 0
  for k in pairs(t) do
    if type(k) ~= "number" or k % 1 ~= 0 or k < 1 or k > n then return false, n end
    count = count + 1
  end
  return count == n, n
end

local json_escape_map = {
  ["\\"] = "\\\\", ["\""] = "\\\"", ["\b"] = "\\b",
  ["\f"] = "\\f", ["\n"] = "\\n", ["\r"] = "\\r", ["\t"] = "\\t",
}
local function json_encode_string(s)
  local out = { '"' }
  for i = 1, #s do
    local c = s:sub(i, i)
    local b = s:byte(i)
    out[#out + 1] = json_escape_map[c] or (b < 32 and string.format("\\u%04x", b)) or c
  end
  out[#out + 1] = '"'
  return table.concat(out)
end

local json_encode_value
json_encode_value = function(v, stack)
  local t = type(v)
  if v == nil then return "null" end
  if t == "boolean" then return v and "true" or "false" end
  if t == "number" then
    if v ~= v or v == math.huge or v == -math.huge then error("unexpected number value '" .. tostring(v) .. "'") end
    return string.format("%.14g", v)  -- 与上游 rxi/json 的数字格式保持一致
  end
  if t == "string" then return json_encode_string(v) end
  if t ~= "table" then return json_encode_string(tostring(v)) end
  stack = stack or {}
  if stack[v] then error("circular reference") end
  stack[v] = true
  local is_array, n = json_is_array(v)
  local parts = {}
  if is_array then
    for i = 1, n do parts[#parts + 1] = json_encode_value(v[i], stack) end
    stack[v] = nil
    return "[" .. table.concat(parts, ",") .. "]"
  end
  local keys = {}
  for k in pairs(v) do keys[#keys + 1] = k end
  table.sort(keys, function(a, b)
    local ta, tb = type(a), type(b)
    if ta ~= tb then return ta == "number" end
    if ta == "number" then return a < b end
    return tostring(a) < tostring(b)
  end)
  for _, k in ipairs(keys) do
    parts[#parts + 1] = json_encode_string(tostring(k)) .. ":" .. json_encode_value(v[k], stack)
  end
  stack[v] = nil
  return "{" .. table.concat(parts, ",") .. "}"
end

local function safe_json(value)
  -- 先直接编码；含循环引用/函数等不可编码值时退回 sanitize 后的确定性子集
  local ok, encoded = pcall(json_encode_value, value)
  if ok then return encoded end
  local san_ok, sanitized = pcall(sanitize, value, 0)
  if san_ok then
    local ok2, encoded2 = pcall(json_encode_value, sanitized)
    if ok2 then return encoded2 end
    print("[svc] safe_json: sanitized encode failed: " .. tostring(encoded2))
  end
  print("[svc] safe_json: encode failed: " .. tostring(encoded))
  return '{"error":"json_encode_failed"}'
end

-- 日志 data 紧凑化：浅层（depth 1）sanitize + 单条编码长度上限，保证同 seed 可复现且响应体可控
local LOG_DATA_MAX = 600
compact_log_data = function(v)
  local ok, san = pcall(sanitize, v, 0, 1)
  if not ok then return "<unserializable>" end
  local ok2, enc = pcall(json_encode_value, san)
  if ok2 and #enc <= LOG_DATA_MAX then return san end
  return { _truncated = true, preview = (ok2 and enc or tostring(v)):sub(1, LOG_DATA_MAX) }
end

local function makeQList(arr)
  return setmetatable(arr, { __index = {
    length = function(self) return #self end,
    at = function(self, i) return self[i + 1] end,
  } })
end

---@param seat integer
local function makeFakePlayer(seat)
  local p = {
    id = seat, seat = seat, state = fk.Player_Trust, _thinking = false, _died = false,
    _reqs = {},       -- 收到的请求队列：{command, data_decoded, data_raw, timeout}
    _replies = {},    -- 待回复（字符串，_checkReply 会尝试 cbor.decode）
    _notify = {},     -- 通知日志
    _screen = "svc_" .. tostring(seat),
  }
  function p:getId() return self.id end
  function p:setId(v) self.id = v end
  function p:getScreenName() return self._screen end
  function p:setScreenName(n) self._screen = n end
  function p:getAvatar() return "guojia" end
  function p:getState() return self.state end
  function p:setState(s) self.state = s end
  function p:doRequest(command, data, timeout, timestamp)
    local decoded_ok, decoded = pcall(cbor.decode, data)
    -- 进入决策边界：把状态从 AI(Trust) 切到 Online，使 Request 等待我们的回复
    if not SVC.setup_done and SVC.is_action_command(command) then
      SVC.setup_done = true
      for _, pl in ipairs(SVC.players) do pl.state = fk.Player_Online end
    end
    -- 只有 Online（等待我们回复）的请求才进入待决策队列；setup 阶段 AI 自答的请求不保留
    if self.state == fk.Player_Online then
      local req = {
        command = command, timeout = timeout, timestamp = timestamp,
        decoded = decoded_ok and decoded or nil,
        raw_type = type(data),
        raw = type(data) == "string" and data or nil,
      }
      table.insert(self._reqs, req)
    end
    log_event("request", command, self.id, decoded_ok and decoded or data)
  end
  function p:waitForReply(timeout)
    local reply = table.remove(self._replies, 1)
    if reply ~= nil then return reply end
    return "__notready"
  end
  function p:doNotify(command, data)
    local decoded_ok, decoded = pcall(cbor.decode, data)
    log_event("notify", command, self.id, decoded_ok and decoded or tostring(data):sub(1, 200))
    if #self._notify < 500 then
      self._notify[#self._notify + 1] = command
    end
  end
  function p:thinking() return self._thinking end
  function p:setThinking(t) self._thinking = t end
  function p:getGameData() return makeQList { 0, 0, 0 } end
  function p:setGameData() end
  function p:isDied() return self._died end
  function p:setDied(d) self._died = d end
  function p:emitKick() end
  function p:getTotalGameTime() return 0 end
  function p:addTotalGameTime() end
  return p
end

-- 需要 Python 参与决策的请求（其余 setup 请求由 AI 自动应答）
local SETUP_COMMANDS = {
  AskForGeneral = true, AskForUseActiveSkill = true, AskForChoices = true,
  AskForChoosePlayers = true, AskForAG = true, MiniGame = true, EmptyRequest = true,
}
function SVC.is_action_command(command)
  if SETUP_COMMANDS[command] then return false end
  -- 技能询问（如洛神）在 setup/回合流程里由 AI 自动应答；oracle 关注出牌/响应的决策
  if command == "AskForSkillInvoke" or command == "AskForChoice" then return false end
  -- 只有出牌阶段（Player.Play=5）的请求才作为决策边界
  local room = SVC.room
  if not room or not room.current or room.current.phase ~= Player.Play then return false end
  return true
end

local function makeFakeRoom()
  local room = {
    id = 1, owner = SVC.players[1], observers = makeQList {}, timeout = 15,
  }
  local npcSeq = 0
  function room:addNpc()
    npcSeq = npcSeq + 1
    local npc = makeFakePlayer(-1 - npcSeq)
    SVC.players[#SVC.players + 1] = npc
    return npc
  end
  function room:removeNpc() end
  function room:getId() return self.id end
  function room:getPlayers() return makeQList(SVC.players) end
  function room:getOwner() return self.owner end
  function room:getObservers() return self.observers end
  function room:hasObserver() return false end
  function room:getTimeout() return self.timeout end
  function room:delay() end
  function room:updatePlayerWinRate() end
  function room:updateGeneralWinRate() end
  function room:gameOver() end
  function room:setRequestTimer() end
  function room:destroyRequestTimer() end
  function room:increaseRefCount() end
  function room:decreaseRefCount() end
  function room:getSessionId() return 0 end
  function room:getSessionData() return "{}" end
  function room:setSessionData() end
  function room:settings() return SVC.settings_encoded end
  return room
end

-- ============ 卡牌映射：我方 (中文名, 花色, 点数) -> ltk card id ============
local SUIT_NAME = { spade = 1, club = 2, heart = 3, diamond = 4 }
local function build_card_index()
  local idx = {}
  for _, card in ipairs(Fk.cards) do
    local cn = Fk:translate(card.name)
    local key = cn .. "|" .. tostring(card.suit) .. "|" .. tostring(card.number)
    idx[key] = idx[key] or {}
    table.insert(idx[key], card.id)
  end
  return idx
end

local function card_ids_for(specs, index, used)
  -- specs: [{name=中文名, suit='spade'|..., number=1..13}]
  local ids = {}
  for _, spec in ipairs(specs) do
    local key = spec.name .. "|" .. tostring(SUIT_NAME[spec.suit] or spec.suit) .. "|" .. tostring(spec.number)
    local list = index[key] or {}
    local picked
    for _, id in ipairs(list) do
      if not used[id] then picked = id; break end
    end
    if picked then
      used[picked] = true
      ids[#ids + 1] = picked
    end
  end
  return ids
end

-- ============ 状态导出 ============
-- 注意：Fk:getCardById(id) 默认返回“锁定视为”过滤后的视图（如小乔【红颜】把♠视为♥），
-- 那是技能视角；状态同步/对拍需要的是真实牌面（printed identity），故统一用 ignoreFilter=true。
local function card_view(card)
  return {
    id = card.id,
    name = Fk:translate(card.name),
    name_key = card.name,
    suit = card.suit,
    number = card.number,
    sub_type = card.sub_type or card.type,
  }
end

local function player_hand_ids(p)
  return p:getCardIds(Player.Hand)
end
local function player_equip_ids(p)
  return p:getCardIds(Player.Equip)
end
local function player_judge_ids(p)
  return p:getCardIds(Player.Judge)
end

local function observer_of(player_id)
  -- 我方 2v2 队伍：seat 1/4 = team 0, 2/3 = team 1
  return (player_id == 1 or player_id == 4) and 0 or 1
end

---@param viewer integer|nil 座位号；nil=全知（oracle 内部用）
function SVC.export_state(viewer)
  local room = SVC.room
  if not room then return { ready = false } end
  local out = {
    schema = "ltk-oracle-state/1.0",
    mode = "m_2v2_mode",
    seat_order = {},
    players = {},
    draw_pile_count = #(room.draw_pile or {}),
    discard_pile = {},
    current = nil,
    phase = nil,
    turn = nil,
    match = { started = room.game_started, ended = room.game_finished },
    hidden = { enemy_hand = "HIDDEN", draw_order = "HIDDEN" },
  }
  for i, p in ipairs(room.players) do
    local pid = p.id
    local seat = p.seat
    local entry = {
      player_id = pid, seat = seat,
      general = p.general, general_name = Fk:translate(p.general),
      role = p.role,
      team = observer_of(seat),
      hp = p.hp, max_hp = p.maxHp, gender = p.gender or 0,
      alive = not p.dead,
      hand_count = #player_hand_ids(p),
      equipment = {},
      judge = {},
      marks = sanitize(p.mark or {}, 0),
    }
    out.seat_order[#out.seat_order + 1] = { seat = seat, player_id = pid }
    -- 影子对局手牌模型：known=识别确认过牌面的手牌；unknown_count=只剩数量的未知槽
    if SVC.hand_model_view then
      local known, unknown = SVC.hand_model_view(p)
      entry.hand_known = known
      entry.hand_unknown_count = unknown
    end
    local visible_hand = viewer == nil or seat == viewer or observer_of(seat) == observer_of(viewer)
    if visible_hand then
      entry.hand = {}
      for _, cid in ipairs(player_hand_ids(p)) do entry.hand[#entry.hand + 1] = card_view(Fk:getCardById(cid, true)) end
    end
    for _, cid in ipairs(player_equip_ids(p)) do entry.equipment[#entry.equipment + 1] = card_view(Fk:getCardById(cid, true)) end
    for _, cid in ipairs(player_judge_ids(p)) do entry.judge[#entry.judge + 1] = card_view(Fk:getCardById(cid, true)) end
    out.players[#out.players + 1] = entry
  end
  for _, cid in ipairs(room.discard_pile or {}) do
    out.discard_pile[#out.discard_pile + 1] = card_view(Fk:getCardById(cid, true))
  end
  local cur = room.current
  if cur then
    out.current = { player_id = cur.id, seat = cur.seat }
    out.phase = cur.phase
    out.turn = room.turn_count or room.turn or nil
  end
  return out
end

-- ============ legal_actions：从 RequestHandler 的 UI 模拟场景导出候选 ============
local function play_candidates(player, handler)
  local scene = handler.scene
  local cards = scene:getAllItems("CardItem")
  local result = { cards = {}, skills = {}, targets = {}, buttons = {} }
  for cid, item in pairs(cards) do
    if item.enabled then
      result.cards[#result.cards + 1] = cid
    end
  end
  for _, item in pairs(scene:getAllItems("SkillButton")) do
    if item.enabled then result.skills[#result.skills + 1] = item.id end
  end
  for pid, item in pairs(scene:getAllItems("Photo")) do
    result.targets[#result.targets + 1] = { player_id = pid, enabled = not not item.enabled }
  end
  for id, item in pairs(scene:getAllItems("Button")) do
    result.buttons[#result.buttons + 1] = { id = id, enabled = not not item.enabled }
  end
  table.sort(result.cards)
  -- 派生 (card, targets) 组合：复用 ltk 自己的 targetFilter
  local combos = {}
  local alive = table.filter(player.room.players, function(p) return not p.dead end)
  for _, cid in ipairs(result.cards) do
    -- 合法动作推导沿用 ltk 的锁定视为视图（如【红颜】♠当♥），与它自己的 targetFilter 语义一致；
    -- 状态导出（export_state）则用真实牌面，避免把技能滤镜误判成手牌不一致。
    local card = Fk:getCardById(cid)
    if card then
      local skill = card:getSkill(player)
      local min_t = skill and skill:getMinTargetNum(player) or 0
      local max_t = skill and skill:getMaxTargetNum(player) or 0
      local legal_targets = {}
      if min_t > 0 then
        for _, to in ipairs(alive) do
          if skill:targetFilter(player, to, {}, {}, card, handler.extra_data) then
            legal_targets[#legal_targets + 1] = to.id
          end
        end
      end
      combos[#combos + 1] = {
        type = "PLAY_CARD", card_id = cid, card_name = Fk:translate(card.name),
        target_min = min_t, target_max = max_t, legal_targets = legal_targets,
      }
    end
  end
  return combos, result
end

local function player_by_seat(room, seat)
  for _, p in ipairs(room.players) do if p.seat == seat then return p end end
  for _, p in ipairs(room.players) do if p.id == seat then return p end end
  return nil
end

function SVC.legal_actions(seat)
  local room = SVC.room
  if not room then return { ready = false } end
  local player = player_by_seat(room, seat)
  if not player then return { error = "unknown_seat" } end
  local fake = SVC.players_by_id[player.id]
  if not fake or #fake._reqs == 0 then
    return { seat = seat, player_id = player.id, pending = false, reason = "no_pending_request" }
  end
  local req = fake._reqs[1]
  local result = {
    seat = seat, player_id = player.id, pending = true,
    command = req.command,
    data = sanitize(req.decoded, 0),
    actions = {},
    ui_candidates = nil,
  }
  local handler_class = room.request_handlers[req.command]
  if handler_class then
    local ok, handler = pcall(function()
      local h = handler_class:new(player, req.decoded)
      h:setup()
      return h
    end)
    if ok and handler then
      local ok2, combos, cand = pcall(play_candidates, player, handler)
      if ok2 then
        result.actions = combos or {}
        result.ui_candidates = cand
      else
        result.ui_error = tostring(combos)
      end
    else
      result.handler_error = tostring(handler)
    end
  end
  return result
end

-- 初始发牌由 drawInit 用 room:tableRandomPick 随机发牌，且发完会 shuffle 牌堆；
-- 因此起手牌注入用“发牌队列”钩子，P1 首回合摸牌用“强制摸牌队列”钩子（见 new_match）。
local function install_deal_hooks()
  if SVC.deal_hooks_installed then return end
  SVC.deal_hooks_installed = true
  local SRB = Fk.Base.ServerRoomBase
  -- 注意：Room 通过 include(ServerRoomBase) 在类定义时拷贝了 mixin 方法，
  -- 必须改 Room 类上的方法（改 ServerRoomBase 表不影响已 include 的 Room）。
  SVC.orig_table_random_pick = Room.tableRandomPick or SRB.tableRandomPick
  local function hooked_random_pick(self, t, n)
    if SVC.deal_queue and #SVC.deal_queue > 0 and t == self.draw_pile and n and #SVC.deal_queue[1] == n then
      -- 第一次命中：按 seat 顺序发我们指定的起手牌
      local ids = table.remove(SVC.deal_queue, 1)
      return table.simpleClone(ids)
    end
    return SVC.orig_table_random_pick(self, t, n)
  end
  Room.tableRandomPick = hooked_random_pick
  SRB.tableRandomPick = hooked_random_pick
  -- 记录 drawCards 调用（调试 2v2 首回合摸 1 的判定）
  SVC.orig_draw_cards = Room.drawCards
  Room.drawCards = function(self, player, num, ...)
    SVC.draw_cards_calls = SVC.draw_cards_calls or {}
    table.insert(SVC.draw_cards_calls, tostring(player and player.seat) .. ":" .. tostring(num))
    return SVC.orig_draw_cards(self, player, num, ...)
  end
  -- 在第一个行动循环开始前应用武将补丁（避免 setup 随机武将的技能影响首回合摸牌，如许褚裸衣）
  if not SVC.action_hook_installed then
    SVC.action_hook_installed = true
    SVC.orig_action = GameLogic.action
    GameLogic.action = function(self)
      if SVC.pending_generals and SVC.patch_generals_fn then
        SVC.patch_generals_fn(SVC.pending_generals)
        SVC.pending_generals = nil
      end
      return SVC.orig_action(self)
    end
  end
  SVC.orig_get_n_cards = Room.getNCards  Room.getNCards = function(self, num, from)
    SVC.get_n_cards_calls = SVC.get_n_cards_calls or {}
    table.insert(SVC.get_n_cards_calls, tostring(num))
    if SVC.force_draws and #SVC.force_draws > 0 and num and #SVC.force_draws[1] == num then
      local ids = table.remove(SVC.force_draws, 1)
      SVC.force_draws_used = (SVC.force_draws_used or 0) + 1
      print("[svc] forced getNCards num=" .. tostring(num) .. " -> " .. tostring(#ids))
      return table.simpleClone(ids)
    end
    return SVC.orig_get_n_cards(self, num, from)
  end
end

-- ============ 状态注入（import_full_state v0） ============
-- 说明：在 setup 完成后的第一个决策边界做“状态打补丁”（武将/体力），
--   起手牌通过牌堆顺序注入，装备/判定/牌堆剩余/当前阶段的中局注入尚未实现（见 README 限制）。
local function patch_generals(by_seat)
  local room = SVC.room
  if not room then return {} end
  local changed = {}
  for _, p in ipairs(room.players) do
    local gid = by_seat[p.seat] or by_seat[tostring(p.seat)]
    if gid and p.general ~= gid and Fk.generals[gid] then
      local names = {}
      for _, sk in ipairs(p:getAllSkills()) do
        if sk.name then names[#names + 1] = "-" .. sk.name end
      end
      if #names > 0 then
        pcall(function() room:handleAddLoseSkills(p, names, nil, false, true) end)
      end
      room:setPlayerGeneral(p, gid, true, true)
      local g = Fk.generals[gid]
      p.maxHp = g.maxHp or g.hp
      p.hp = g.hp or p.maxHp
      room:setPlayerMark(p, "ExtraAttachedSkills", {})
      pcall(function() room.logic:attachGeneralSkillsToPlayer(p) end)
      changed[#changed + 1] = { seat = p.seat, general = gid }
    end
  end
  return changed
end

  local function patch_hp(by_seat)
  local room = SVC.room
  local changed = {}
  for _, p in ipairs(room.players) do
    local v = by_seat[tostring(p.seat)]
    if v then
      if v.hp then p.hp = v.hp end
      if v.max_hp then p.maxHp = v.max_hp end
      changed[#changed + 1] = { seat = p.seat, hp = p.hp, max_hp = p.maxHp }
    end
  end
  return changed
end

--- 从“我方 GameWorld 开局状态”导入：武将/起手牌/体力。
SVC.patch_generals_fn = patch_generals
function SVC.import_full_state(state)
  if not SVC.room then return { ok = false, error = "no_match" } end
  local report = { ok = true, schema = "ltk-import-report/1.0", patches = {}, diffs = {} }
  -- 1) 武将（按 seat）
  if state.generals_by_seat then
    report.patches.generals = patch_generals(state.generals_by_seat)
  end
  -- 2) 体力
  if state.hp_by_seat then
    report.patches.hp = patch_hp(state.hp_by_seat)
  end
  -- 3) 校验起手牌/武将是否与期望一致
  local obs = SVC.export_state(nil)
  if state.hands_by_seat then
    for _, p in ipairs(obs.players) do
      local want = state.hands_by_seat[tostring(p.seat)] or state.hands_by_seat[p.seat]
      if want then
        local got = {}
        for _, c in ipairs(p.hand or {}) do
          got[#got + 1] = { name = c.name, suit = c.suit, number = c.number }
        end
        local function key(c)
          local suit = c.suit
          if type(suit) == "number" then suit = ({ "spade", "club", "heart", "diamond" })[suit] or tostring(suit) end
          if type(c.suit) == "string" and SUIT_NAME[c.suit] then suit = c.suit end
          return tostring(c.name) .. "|" .. tostring(suit) .. "|" .. tostring(c.number)
        end
        local got_count, want_count = {}, {}
        for _, c in ipairs(got) do got_count[key(c)] = (got_count[key(c)] or 0) + 1 end
        for _, c in ipairs(want) do want_count[key(c)] = (want_count[key(c)] or 0) + 1 end
        local diff = {}
        for k, n in pairs(want_count) do if (got_count[k] or 0) ~= n then diff[#diff + 1] = { card = k, want = n, got = got_count[k] or 0 } end end
        for k, n in pairs(got_count) do if (want_count[k] or 0) ~= n then diff[#diff + 1] = { card = k, want = want_count[k] or 0, got = n } end end
        if #diff > 0 then
          report.diffs[#report.diffs + 1] = { kind = "hand_mismatch", seat = p.seat, diff = diff }
        end
      end
    end
  end
  report.state = SVC.export_state(nil)
  return report
end

-- ============ 匹配驱动 ============
local function resume_until_boundary(max_steps)
  local room = SVC.room
  RoomInstance = room
  local steps = 0
  while steps < (max_steps or 3000) do
    steps = steps + 1
    local finished, rest = room:resume()
    -- 检查是否已有可交互请求（某个 fake player 有未回复请求）
    for _, fake in ipairs(SVC.players) do
      if #fake._reqs > 0 then
        RoomInstance = nil
        return { boundary = true, finished = false, steps = steps }
      end
    end
    if finished or room.game_finished then
      RoomInstance = nil
      return { boundary = false, finished = true, steps = steps }
    end
    if SVC.setup_done and not SVC.boundary_consumed and #SVC.setup_requests > 0 then
      -- 无
    end
  end
  RoomInstance = nil
  return { boundary = false, timeout = true, steps = steps }
end

-- setup 阶段由 AI 自动应答（Trust），到达第一个 action 请求时切 Online 并停下。
-- 说明：Request:ask 内部会轮询；Trust 状态下 AI 立即作答，因此 setup 请求会被消费掉。
local function auto_setup_step()
  local room = SVC.room
  RoomInstance = room
  local finished = room:resume()
  RoomInstance = nil
  return finished
end

function SVC.new_match(params)
  -- 清理旧状态
  Fk.getAllCardIds = SVC.original_get_all_card_ids
  -- 注意：Fk.getGeneralsRandomly 不在这里恢复 —— 确定性选将钩子需常驻（见文件顶部）
  SVC.log = {}
  SVC.seq = 0
  SVC.setup_done = false
  SVC.boundary = false
  SVC.pending_generals = nil
  SVC.get_n_cards_calls = {}
  SVC.draw_cards_calls = {}
  SVC.disabled = {}
  -- 影子对局：已知牌/未知槽模型、校正与模拟事件记录（定义见文件后部 SVC.reset_shadow）
  if SVC.resolve_generals then SVC.resolve_generals(params) end
  if SVC.reset_shadow then SVC.reset_shadow() end
  math.randomseed(params.seed or 1)
  SVC.config = params

  local card_index = build_card_index()
  local used = {}
  local deck_ids = {}
  -- 黄金 2v2 牌堆（卡牌数据/golden_2v2.json 的 160 张）：shadow/live 必须限定此池，
  -- 避免 gamemode 扩展里的其它模式卡（如 vanished_dragon_cards 的烂银甲）进入手牌/牌堆。
  local deck_audit = nil
  SVC.deck_allowed = nil
  if params.deck and #params.deck > 0 then
    local allowed, missing = {}, {}
    for _, spec in ipairs(params.deck) do
      local key = tostring(spec.name) .. "|" .. tostring(SUIT_NAME[spec.suit] or spec.suit) .. "|" .. tostring(spec.number)
      local list = card_index[key] or {}
      local picked
      for _, id in ipairs(list) do
        if not used[id] then picked = id; break end
      end
      if picked then
        used[picked] = true
        allowed[picked] = true
        deck_ids[#deck_ids + 1] = picked
      else
        missing[#missing + 1] = { name = spec.name, suit = spec.suit, number = spec.number }
      end
    end
    SVC.deck_allowed = allowed
    deck_audit = { requested = #params.deck, matched = #deck_ids, missing = missing }
  end

  -- 我方 2v2 profile：起手 4/4/4/5（seat4 +1 由 2v2 rule 处理）
  SVC.deal_queue = nil
  SVC.force_draws = nil
  if params.opening_hands then
    -- 起手牌不好用“牌堆顺序”注入：ltk drawInit 用 room:tableRandomPick 随机发牌，
    -- 且发完会 shuffle 牌堆。这里用发牌队列钩子（install_deal_hooks）精确发牌；
    -- P1 首回合摸牌用强制摸牌队列（extra_deck）。
    local deal = {}
    local deal_debug = {}
    for seat = 1, 4 do
      local specs = params.opening_hands[tostring(seat)] or params.opening_hands[seat] or {}
      local ids = card_ids_for(specs, card_index, used)
      deal[seat] = ids
      -- 注入诊断：requested 与 matched 不等说明我方 fixture 的某张牌在 ltk 卡池里找不到
      deal_debug[seat] = { requested = #specs, matched = #ids }
    end
    SVC.deal_debug = deal_debug
    SVC.deal_queue = { deal[1], deal[2], deal[3], deal[4] }
    local extra = {}
    for _, spec in ipairs(params.extra_deck or {}) do
      local ids = card_ids_for({ spec }, card_index, used)
      for _, id in ipairs(ids) do extra[#extra + 1] = id end
    end
    if #extra > 0 then SVC.force_draws = { extra }; SVC.force_draws_used = 0 end
    -- 起手牌由队列发放；牌堆用黄金白名单（若给了 deck）或全部牌（离线对拍模式）
    if not deck_audit then
      for _, card in ipairs(Fk.cards) do deck_ids[#deck_ids + 1] = card.id end
    end
  elseif not deck_audit then
    for _, card in ipairs(Fk.cards) do deck_ids[#deck_ids + 1] = card.id end
  end
  install_deal_hooks()

  -- 记录本局实际牌堆快照（供差分场景构造合法起手牌）
  SVC.deck_snapshot = deck_ids
  -- 让 prepareDrawPile 使用我们的牌序（仅在需要严格牌序时；起手注入模式下用默认）
  if not params.opening_hands then
    SVC.original_get_all_card_ids = SVC.original_get_all_card_ids or Fk.getAllCardIds
    Fk.getAllCardIds = function(self) return deck_ids end
  end

  -- 让选将池恰好包含指定武将（按 seat 目标给出）：确定性钩子常驻，这里只切换显式将池
  if params.generals and #params.generals > 0 then
    SVC.pending_generals = params.generals
  end

  -- 让 prepareDrawPile 使用我们的牌序（起手注入模式下牌堆用默认）
  SVC.injected_deck = params.opening_hands and nil or deck_ids
  if not SVC.prepare_hook_installed then
    SVC.prepare_hook_installed = true
    print("[svc] installing prepareDrawPile hook; GameLogic=" .. tostring(GameLogic) .. " fn=" .. tostring(GameLogic.prepareDrawPile))
    GameLogic.prepareDrawPile = function(self)
      if SVC.injected_deck then
        print("[svc] prepareDrawPile hook: injected deck " .. tostring(#SVC.injected_deck))
        self.room:prepareDrawPile(table.simpleClone(SVC.injected_deck))
        self.room:doBroadcastNotify("PrepareDrawPile", self.room.draw_pile)
      else
        SVC.original_prepare_draw_pile(self)
      end
    end
    -- 额外观察：CardManager.prepareDrawPile 实际被谁调用
    local CardManager = require "ltk.core.room.card_manager"
    local orig_cm = CardManager.prepareDrawPile
    CardManager.prepareDrawPile = function(self, new_pile)
      print("[svc] CardManager:prepareDrawPile new=" .. tostring(new_pile ~= nil))
      return orig_cm(self, new_pile)
    end
  end

  SVC.players = {}
  SVC.players_by_id = {}
  for i = 1, 4 do
    local p = makeFakePlayer(i)
    p.state = fk.Player_Trust
    SVC.players[i] = p
    SVC.players_by_id[i] = p
  end
  SVC.settings_encoded = cbor.encode {
    gameMode = "m_2v2_mode", playerNum = 4,
    enableFreeAssign = false, enableDeputy = false, enableObserverViewCard = false,
    generalNum = 3, generalTimeout = 10, luckTime = 0, password = "",
    disabledPack = {}, disabledGenerals = {}, timeout = 15, disableSameConvert = false,
    bpObserverViewPick = false, enable2v2BP = false, enable2v2Duel = false, enableLimitFeiyang = false,
    bpGeneralNum = 24, bpBanNum = 2, bpReserveNum = 5, bpTimeout = 15,
    _game = { enableDeputy = false, generalTimeout = 10, luckTime = 0, timeoutAsGeneralTimeout = false },
    _mode = {},
  }
  SVC.fake_room = makeFakeRoom()
  SVC.room = Room:new(SVC.fake_room)
  -- 房间自带 RNG（ServerRoomBase:__init__ 里 fk.rand(math.random(os.time()))），os.time() 使
  -- 选将/洗牌不可复现；按 seed 重置后同 seed 才能跨进程确定性复现（run_checks digest 检查）。
  SVC.room:randomseed(params.seed or 1)
  -- 影子对局钩子：拦截房间广播（GameLog/Animate），产出带技能归属的模拟器日志
  if SVC.install_shadow_hooks then SVC.install_shadow_hooks() end
  SVC.players_by_id = SVC.players_by_id or {}
  for _, p in ipairs(SVC.players) do SVC.players_by_id[p.id] = p end

  SVC.trace_source = "SETUP"
  SVC.trace_frame = nil
  -- 驱动 setup：Trust 状态下 AI 自动应答；到达 action 请求时 fake doRequest 会切 Online 并停
  local ok, err = xpcall(function()
    local steps = 0
    RoomInstance = SVC.room
    SVC.room:resume()
    while steps < 3000 do
      steps = steps + 1
      local finished = SVC.room:resume()
      if SVC.setup_done then break end
      if finished or SVC.room.game_finished then break end
    end
    RoomInstance = nil
  end, function(e) return tostring(e) .. "\n" .. debug.traceback("", 2) end)
  if not ok then
    return { ok = false, phase = "setup", error = tostring(err) }
  end

  -- 若到达 action 边界，把请求留在队列里，等待 Python legal_actions/apply
  local at_boundary = SVC.setup_done
  local force_left = SVC.force_draws and #SVC.force_draws or 0
  local force_used = SVC.force_draws_used or 0
  -- 恢复全局 hook（选将钩子常驻，不恢复）
  Fk.getAllCardIds = SVC.original_get_all_card_ids
  SVC.injected_deck = nil
  SVC.deal_queue = nil
  SVC.force_draws = nil
  -- 调试信息：注入牌序前 8 张（Fk:getCardById 可能访问 currentRoom，需临时设置 RoomInstance）
  local deck_probe = {}
  local probe_prev = RoomInstance
  RoomInstance = SVC.room
  for i = 1, math.min(8, #deck_ids) do
    local card = Fk:getCardById(deck_ids[i])
    if card then deck_probe[#deck_probe + 1] = { id = card.id, name = Fk:translate(card.name), suit = card.suit, number = card.number } end
  end
  RoomInstance = probe_prev

  return {
    ok = true, phase = at_boundary and "action" or "finished",
    boundary = at_boundary,
    game_started = SVC.room.game_started, game_finished = SVC.room.game_finished,
    generals = (function()
      local g = {}
      for _, p in ipairs(SVC.room.players) do
        g[#g + 1] = { seat = p.seat, player_id = p.id, general = p.general, general_name = Fk:translate(p.general), hp = p.hp, max_hp = p.maxHp }
      end
      return g
    end)(),
    hand_counts = (function()
      local h = {}
      for _, p in ipairs(SVC.room.players) do h[tostring(p.seat)] = #player_hand_ids(p) end
      return h
    end)(),
    seed = params.seed,
    deck_probe = deck_probe,
    deck_size = #deck_ids,
    deck_audit = deck_audit,
    allowed_cards = SVC.deck_allowed ~= nil,
    deal_debug = SVC.deal_debug,
    opening_requested = params.opening_hands ~= nil,
    force_draws_left = force_left,
    force_draws_used = force_used,
    get_n_cards_calls = SVC.get_n_cards_calls or {},
    draw_cards_calls = SVC.draw_cards_calls or {},
  }
end

-- ============ apply ============
local function queue_reply(fake, command, value)
  -- MiniGame 的 receive_decode=false：直接回原始值；其它命令客户端回的是 cbor 编码表
  if command == "MiniGame" then
    table.insert(fake._replies, value)
  else
    table.insert(fake._replies, cbor.encode(value))
  end
end

function SVC.apply(seat, action, max_steps, max_ms)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  local player = player_by_seat(room, seat)
  if not player then return { ok = false, error = "unknown_seat" } end
  local fake = SVC.players_by_id[player.id]
  if not fake or #fake._reqs == 0 then return { ok = false, error = "no_pending_request" } end
  local req = table.remove(fake._reqs, 1)
  local kind = action.kind

  if kind == "ai" then
    local ai = player.ai
    ai.command = req.command
    ai.data = req.decoded
    local ok, reply = pcall(function() return ai:makeReply() end)
    if not ok then return { ok = false, error = "ai_failed:" .. tostring(reply) } end
    if reply == nil then reply = "__cancel" end
    if type(reply) == "string" and reply == "" then reply = "__cancel" end
    table.insert(fake._replies, type(reply) == "table" and cbor.encode(reply) or reply)
    log_event("reply", req.command, player.id, { ai = true, reply = reply })
  elseif kind == "cancel" then
    table.insert(fake._replies, "__cancel")
    log_event("reply", req.command, player.id, { cancel = true })
  elseif kind == "reply" then
    queue_reply(fake, req.command, action.value)
    log_event("reply", req.command, player.id, { value = action.value })
  elseif kind == "play_card" then
    queue_reply(fake, req.command, { card = action.card_id, targets = action.targets or {} })
    log_event("reply", req.command, player.id, { play_card = action.card_id, targets = action.targets })
  elseif kind == "use_skill" then
    queue_reply(fake, req.command, {
      card = { skill = action.skill, subcards = action.cards or {} },
      targets = action.targets or {},
    })
    log_event("reply", req.command, player.id, { use_skill = action.skill })
  else
    return { ok = false, error = "unknown_action_kind:" .. tostring(kind) }
  end

  -- 继续推进到下一个边界（影子对局 confirmed_play / set_state 复用同一驱动）
  local ok2, res = xpcall(function()
    return SVC.drive_to_boundary(room, max_steps or 3000, max_ms or 800)
  end, function(e) return tostring(e) .. "\n" .. debug.traceback("", 2) end)
  if not ok2 then return { ok = false, error = tostring(res) } end
  return { ok = true, step = res }
end

-- ============ observe / log / replay ============
function SVC.observe(seat, full)
  if full then return { ok = true, state = SVC.export_state(nil), log_size = #SVC.log } end
  local viewer = nil
  if seat then
    -- 协议里的 seat 一律指 ltk 座次 p.seat（2v2 下 p.seat 与 p.id 会被 assignRoles 打乱，
    -- 因此不能用 p.id == seat 命中，否则 observe(seat=1) 会解析到别的玩家、隐藏信息错位）。
    for _, p in ipairs(SVC.room.players) do
      if p.seat == seat then viewer = p.seat; break end
    end
    if viewer == nil then
      -- 兼容按 player_id 查询（旧调用方），仍换算成座次
      for _, p in ipairs(SVC.room.players) do
        if p.id == seat then viewer = p.seat; break end
      end
    end
  end
  return { ok = true, state = SVC.export_state(viewer), log_size = #SVC.log }
end

function SVC.export_log()
  return { ok = true, log = SVC.log }
end

function SVC.digest_payload()
  return safe_json({ state = SVC.export_state(nil), log = SVC.log })
end

-- =====================================================================================
-- 影子对局（shadow match）：本地模拟持续运行 + 识别动态校正
--
-- 设计：
--   * 手牌模型：模拟器内部仍有具体牌（ltk 引擎必须如此），但对识别/日志暴露为
--     「已知牌（card_known）+ 未知槽（只记数量，不编牌面）」。未知槽里的具体牌面不对外暴露。
--   * 任意帧校正：set_state(patch) 支持 hp/alive/手牌数/摸牌数/装备/判定/回合/阶段/牌堆计数，
--     以及 reveal(seat, card) 把识别确认的牌落位到座位；每次校正写 SIM_CORRECTION。
--   * 识别到对手出牌：confirmed_play(seat, card, targets) 先从该座位手牌移除（优先精确牌面，
--     其次识别补充，再次未知槽并标“待确认”），再进入 ltk 结算，产出技能/效果事件。
--   * 模拟器日志：拦截房间广播，"GameLog"（含 #UseCard/#Damage/#InvokeSkill 等）与
--     "Animate"(InvokeSkill/InvokeUltSkill) 记录为结构化事件；技能事件带发动者、技能名、
--     目标、可推断的费用（同一气泡内先行失去体力/弃牌）、证据帧号。来源标注 SIM/CONFIRMED/CORRECTED。
-- =====================================================================================

local SUIT_BY_NAME = { spade = 1, club = 2, heart = 3, diamond = 4 }
local PHASE_BY_NAME = {
  PREPARE = Player.Start, START = Player.Start, JUDGE = Player.Judge, DRAW = Player.Draw,
  PLAY = Player.Play, DISCARD = Player.Discard, FINISH = Player.Finish, END = Player.Finish,
}

SVC.trace_source = "SETUP"   -- SETUP / CONFIRMED / CORRECTED / AI
SVC.trace_frame = nil
SVC.deck_allowed = nil       -- 黄金 2v2 牌堆白名单（card id -> true）；nil=不限
SVC.card_known = {}
SVC.card_source = {}
SVC.corrections = {}
SVC.shadow_pending = {}
SVC.sim_events = {}
SVC.event_seq = 0
SVC.last_frame = nil

SVC.reset_shadow = function()
  SVC.card_known = {}
  SVC.card_source = {}
  SVC.corrections = {}
  SVC.shadow_pending = {}
  SVC.sim_events = {}
  SVC.event_seq = 0
  SVC.last_frame = nil
end

local function record_sim_event(ev)
  SVC.event_seq = SVC.event_seq + 1
  ev.seq = SVC.event_seq
  ev.source = ev.source or "SIM"
  SVC.sim_events[#SVC.sim_events + 1] = ev
  if #SVC.sim_events > 20000 then table.remove(SVC.sim_events, 1) end
  return ev
end

local function record_correction(kind, seat, before, after, reason, applied, extra)
  local rec = {
    kind = "SIM_CORRECTION", correction = kind, seat = seat,
    before = before, after = after, reason = reason,
    evidence_frame = SVC.last_frame, applied = applied ~= false,
    source = "CORRECTED",
  }
  if extra then for k, v in pairs(extra) do rec[k] = v end end
  SVC.corrections[#SVC.corrections + 1] = rec
  if not rec.applied then SVC.shadow_pending[#SVC.shadow_pending + 1] = rec end
  return rec
end

local function record_pending(kind, seat, spec, reason, extra)
  local rec = {
    kind = "PENDING", correction = kind, seat = seat, spec = spec, reason = reason,
    evidence_frame = SVC.last_frame, applied = false, source = "CORRECTED",
  }
  if extra then for k, v in pairs(extra) do rec[k] = v end end
  SVC.shadow_pending[#SVC.shadow_pending + 1] = rec
  return rec
end

-- ---- 卡牌牌面匹配 ----
local function spec_name(spec)
  if type(spec) == "table" then return spec.name or spec.name_zh end
  return tostring(spec)
end
local function spec_suit(spec)
  if type(spec) ~= "table" then return nil end
  local s = spec.suit
  if type(s) == "string" then
    if SUIT_BY_NAME[s] then return SUIT_BY_NAME[s] end
    local n = tonumber(s); if n then return n end
    return nil
  end
  return s
end
local function spec_number(spec)
  if type(spec) ~= "table" then return nil end
  return spec.number or spec.rank
end
local function card_matches_spec(card, spec)
  if not card then return false end
  local name = spec_name(spec)
  if name and name ~= "" and Fk:translate(card.name) ~= name then return false end
  local suit = spec_suit(spec)
  if suit and card.suit ~= suit then return false end
  local num = spec_number(spec)
  if num and card.number ~= num then return false end
  return true
end
local function card_brief(card)
  if not card then return nil end
  local skill_names = {}
  for _, sk in ipairs(card.skillNames or {}) do skill_names[#skill_names + 1] = sk end
  return { id = card.id, name = Fk:translate(card.name), suit = card.suit, number = card.number,
           type = card.type, sub_type = card.sub_type, skill_names = skill_names }
end

-- ---- 区域/移动 ----
local function remove_from_piles(room, id)
  table.removeOne(room.draw_pile or {}, id)
  table.removeOne(room.discard_pile or {}, id)
  table.removeOne(room.void or {}, id)
  table.removeOne(room.processing_area or {}, id)
end
local function zone_of_player_card(p, id)
  for _, za in ipairs({ Player.Hand, Player.Equip, Player.Judge }) do
    if table.contains(p:getCardIds(za), id) then return za end
  end
  return nil
end
local function move_card_into_zone(room, p, id, player_area)
  -- 从原持有者/原区域摘下
  for _, op in ipairs(room.players) do
    local za = zone_of_player_card(op, id)
    if za then op:removeCards(za, { id }) end
  end
  remove_from_piles(room, id)
  p:addCards(player_area, { id })
  local area_map = { [Player.Hand] = Card.PlayerHand, [Player.Equip] = Card.PlayerEquip, [Player.Judge] = Card.PlayerJudge }
  room:setCardArea(id, area_map[player_area], p.id)
end
local function move_to_discard(room, p, player_area, ids)
  if #ids == 0 then return end
  p:removeCards(player_area, ids)
  for _, id in ipairs(ids) do
    room:setCardArea(id, Card.DiscardPile, nil)
    table.insert(room.discard_pile, id)
  end
end
local function find_free_card(room, spec)
  for _, id in ipairs(room.draw_pile or {}) do
    if card_matches_spec(Fk:getCardById(id, true), spec) then return id, Card.DrawPile end
  end
  for _, id in ipairs(room.discard_pile or {}) do
    if card_matches_spec(Fk:getCardById(id, true), spec) then return id, Card.DiscardPile end
  end
  for _, id in ipairs(room.void or {}) do
    if card_matches_spec(Fk:getCardById(id, true), spec) then return id, Card.Void end
  end
  return nil, nil
end

-- ---- 手牌模型 ----
SVC.hand_model_view = function(p)
  local known, unknown = {}, 0
  for _, cid in ipairs(p:getCardIds(Player.Hand)) do
    local c = Fk:getCardById(cid, true)
    if c and SVC.card_known[cid] then
      known[#known + 1] = card_brief(c)
    else
      unknown = unknown + 1
    end
  end
  return known, unknown
end

-- 把一张识别确认的牌落位到玩家手牌：优先精确牌面，其次从牌堆/弃牌/虚空“识别补充”，否则待确认
local function land_card_to_hand(room, p, spec)
  for _, cid in ipairs(p:getCardIds(Player.Hand)) do
    if card_matches_spec(Fk:getCardById(cid, true), spec) then
      SVC.card_known[cid] = true
      SVC.card_source[cid] = "hand_exact"
      return cid, "hand_exact", false
    end
  end
  local id = find_free_card(room, spec)
  if id then
    move_card_into_zone(room, p, id, Player.Hand)
    SVC.card_known[id] = true
    SVC.card_source[id] = "recognized_supplement"
    return id, "supplement", false
  end
  -- 不伪造牌面：若手牌还有未知槽，仅返回一个未知槽并标待确认（其真实牌面不会对外暴露）
  for _, cid in ipairs(p:getCardIds(Player.Hand)) do
    if not SVC.card_known[cid] then return cid, "unknown_slot", true end
  end
  return nil, "not_found", true
end

local function adjust_hand_count(room, p, target, reason)
  local before = #p:getCardIds(Player.Hand)
  if target == before then return { before = before, after = before, drawn = {}, removed = {}, changed = false } end
  local drawn, removed = {}, {}
  if target > before then
    for _ = 1, target - before do
      local id = room.draw_pile and room.draw_pile[#room.draw_pile]
      if not id then break end
      table.remove(room.draw_pile)
      p:addCards(Player.Hand, { id })
      room:setCardArea(id, Card.PlayerHand, p.id)
      drawn[#drawn + 1] = id
    end
  else
    local need = before - target
    local hand = p:getCardIds(Player.Hand)
    for _, cid in ipairs(hand) do
      if #removed >= need then break end
      if not SVC.card_known[cid] then removed[#removed + 1] = cid end
    end
    for i = #hand, 1, -1 do
      if #removed >= need then break end
      local cid = hand[i]
      if not table.contains(removed, cid) then removed[#removed + 1] = cid end
    end
    move_to_discard(room, p, Player.Hand, removed)
  end
  local after = #p:getCardIds(Player.Hand)
  local rec = record_correction("hand_count", p.seat, before, after, reason, true,
    { drawn = drawn, removed = removed, unknown_after = select(2, SVC.hand_model_view(p)) })
  return { before = before, after = after, drawn = drawn, removed = removed, changed = true, rec = rec }
end

local function sync_player_zone(room, p, zone, specs, correction_kind)
  local current = p:getCardIds(zone)
  local want = {}
  for _, spec in ipairs(specs or {}) do want[#want + 1] = { spec = spec, used = false } end
  local removed = {}
  for _, cid in ipairs(current) do
    local c = Fk:getCardById(cid, true)
    local matched = false
    for _, w in ipairs(want) do
      if not w.used and card_matches_spec(c, w.spec) then w.used = true; matched = true; break end
    end
    if not matched then removed[#removed + 1] = cid end
  end
  if #removed > 0 then move_to_discard(room, p, zone, removed) end
  local added, pending = {}, 0
  for _, w in ipairs(want) do
    if not w.used then
      local cid = find_free_card(room, w.spec)
      if not cid then
        -- 自己手牌里若已有该牌面，也允许移到装备/判定区
        for _, hid in ipairs(p:getCardIds(Player.Hand)) do
          if card_matches_spec(Fk:getCardById(hid, true), w.spec) then cid = hid; break end
        end
      end
      if cid then
        move_card_into_zone(room, p, cid, zone)
        SVC.card_known[cid] = true
        added[#added + 1] = cid
      else
        pending = pending + 1
        record_pending(correction_kind, p.seat, w.spec, "牌池中无法唯一定位该牌面（保持未知）")
      end
    end
  end
  local after = p:getCardIds(zone)
  if #added == 0 and #removed == 0 and pending == 0 then
    return nil  -- 与识别事实已一致：不产生 SIM_CORRECTION 噪声
  end
  return record_correction(correction_kind, p.seat, { cards = current }, { cards = after }, "识别事实覆盖", true,
    { added = added, removed = removed, pending = pending })
end

-- ---- 房间广播拦截：产生带技能归属的模拟器日志 ----
SVC.install_shadow_hooks = function()
  if SVC.shadow_hooks_installed then return end
  SVC.shadow_hooks_installed = true
  local SRB = Fk.Base.ServerRoomBase
  SVC.orig_do_broadcast_notify = Room.doBroadcastNotify or SRB.doBroadcastNotify
  local cost_types = { ["#LoseHP"] = true, ["#LoseHp"] = true, ["#LoseMaxHp"] = true, ["#LoseMaxHP"] = true,
                       ["#DiscardCard"] = true, ["#DiscardCards"] = true }

  local function capture(command, data)
    if type(data) ~= "table" then return end
    if command == "GameLog" then
      local arg_zh = type(data.arg) == "string" and Fk:translate(data.arg) or nil
      local card_info = nil
      if type(data.card) == "table" then
        -- #UseCard/#UseCardToTargets 的 card 可能是 Card 对象，也可能是 {card} 包装表
        local c = data.card
        if c.name == nil and type(c[1]) == "table" then c = c[1] end
        if type(c) == "table" and c.name ~= nil then card_info = card_brief(c) end
      end
      if card_info == nil then card_info = sanitize(data.card, 0, 1) end
      local ev = {
        kind = "game_log", log_type = data.type, from = data.from, to = sanitize(data.to, 0, 1),
        arg = data.arg, arg2 = data.arg2, arg_zh = arg_zh,
        player = data.player, card = card_info,
        evidence_frame = SVC.last_frame, source = "SIM",
        trace_source = SVC.trace_source, trace_frame = SVC.trace_frame,
      }
      if card_info and card_info.id and SVC.deck_allowed then
        ev.card_allowed = SVC.deck_allowed[card_info.id] and true or false
      end
      if data.type == "#InvokeSkill" or data.type == "#InvokeSkillTo" then
        ev.kind = "skill"
        ev.trace_source = SVC.trace_source
        ev.trace_frame = SVC.trace_frame
        ev.skill = data.arg
        ev.skill_zh = Fk:translate(data.arg)
        -- 以 # 开头的是牌/装备技能（如 #qinggang_sword_skill）；其余由 Python 侧按武将技能表归类
        ev.skill_class = (type(data.arg) == "string" and data.arg:sub(1, 1) == "#") and "card_skill" or "skill_candidate"
        ev.targets = sanitize(data.to, 0, 1)
        local costs = {}
        for i = #SVC.sim_events, math.max(1, #SVC.sim_events - 12), -1 do
          local prev = SVC.sim_events[i]
          if prev.log_type == "#UseCard" or prev.kind == "skill" then break end
          if prev.kind == "game_log" and prev.from == data.from and cost_types[prev.log_type] then
            costs[#costs + 1] = { type = prev.log_type, arg = prev.arg, arg_zh = prev.arg_zh }
          end
        end
        ev.cost = costs
      end
      record_sim_event(ev)
    elseif command == "Animate" then
      if data.type == "InvokeSkill" or data.type == "InvokeUltSkill" then
        record_sim_event({
          kind = "skill_anim", skill = data.name,
          skill_zh = data.name and Fk:translate(data.name) or nil,
          player_id = data.player, skill_type = data.skill_type,
          evidence_frame = SVC.last_frame, source = "SIM",
          trace_source = SVC.trace_source, trace_frame = SVC.trace_frame,
        })
      end
    end
  end

  local function hooked(self, command, data, players)
    local ok, err = pcall(capture, command, data)
    if not ok then print("[svc] shadow capture error: " .. tostring(err)) end
    return SVC.orig_do_broadcast_notify(self, command, data, players)
  end
  Room.doBroadcastNotify = hooked
  SRB.doBroadcastNotify = hooked
end

-- ---- 通用推进：resume 到下一个待决策请求 ----
SVC.drive_to_boundary = function(room, max_steps, max_ms)
  local steps = 0
  local clock0 = os.clock()
  RoomInstance = room
  while steps < (max_steps or 3000) do
    if max_ms and (os.clock() - clock0) * 1000 > max_ms then
      RoomInstance = nil
      return { boundary = false, timeout = true, steps = steps, max_ms_exceeded = true }
    end
    steps = steps + 1
    local finished = room:resume()
    for _, f in ipairs(SVC.players) do
      if #f._reqs > 0 then
        RoomInstance = nil
        return { boundary = true, finished = false, steps = steps }
      end
    end
    if finished or room.game_finished then
      RoomInstance = nil
      return { boundary = false, finished = true, steps = steps }
    end
  end
  RoomInstance = nil
  return { boundary = false, timeout = true, steps = steps }
end

-- ---- 卡在 ltk 内部子请求：用安全取消逐个回掉，推进到目标座位的出牌边界 ----
function SVC.abort_pending(seat, max_rounds, end_turn)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  local maxr = max_rounds or 24
  end_turn = end_turn and true or false
  local aborted = 0
  local last_cmd = nil
  for _ = 1, maxr do
    local target = nil
    local any_pending = false
    for _, f in ipairs(SVC.players or {}) do
      if #f._reqs > 0 then
        any_pending = true
        local fseat = f.player and f.player.seat
        if seat == nil or fseat == tonumber(seat) then target = f; break end
      end
    end
    if not any_pending then break end
    if not target then
      local f0 = nil
      for _, f in ipairs(SVC.players or {}) do
        if #f._reqs > 0 then f0 = f; break end
      end
      if not (end_turn and f0) then
        return { ok = true, aborted = aborted, pending_seat = f0 and f0.player and f0.player.seat,
                 command = f0 and f0._reqs[1] and f0._reqs[1].command, not_target = true }
      end
      target = f0  -- 对齐模式：先把挡路的其他座位请求安全取消/跳过
    end
    local req = target._reqs[1]
    last_cmd = req.command
    if last_cmd == "PlayCard" or last_cmd == "AskForUseCard" then
      local tseat = target.player and target.player.seat
      if seat == nil or tseat == tonumber(seat) then
        return { ok = true, aborted = aborted, boundary = true, pending_seat = tseat, command = last_cmd }
      end
      if not end_turn then
        return { ok = true, aborted = aborted, boundary = true, pending_seat = tseat, command = last_cmd, not_target = true }
      end
      -- 对齐到识别座位：用 End（取消本次出牌决定）跳过其他座位的出牌阶段，不替其出牌
      table.remove(target._reqs, 1)
      table.insert(target._replies, "__cancel")
      aborted = aborted + 1
      local ok0 = pcall(SVC.drive_to_boundary, room, 300, 500)
      if not ok0 then return { ok = false, error = "drive_failed", aborted = aborted } end
      -- 继续循环
    else
      table.remove(target._reqs, 1)
      table.insert(target._replies, "__cancel")
      aborted = aborted + 1
      local ok0 = pcall(SVC.drive_to_boundary, room, 200, 400)
      if not ok0 then return { ok = false, error = "drive_failed", aborted = aborted } end
    end
  end
  local f1 = nil
  for _, f in ipairs(SVC.players or {}) do
    if #f._reqs > 0 then f1 = f; break end
  end
  return { ok = true, aborted = aborted, boundary = false, timeout = true,
           pending_seat = f1 and f1.player and f1.player.seat,
           command = f1 and f1._reqs[1] and f1._reqs[1].command }
end

-- ---- 只读 AI 建议（side-channel）：不写日志/不产生事件/不推进房间 ----
function SVC.suggest_action(seat)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  local p = player_by_seat(room, tonumber(seat) or seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  local fake = SVC.players_by_id[p.id]
  if not fake or #fake._reqs == 0 then return { ok = false, error = "no_pending_request" } end
  local req = fake._reqs[1]
  local ai = p.ai
  ai.command = req.command
  ai.data = req.decoded
  local ok, reply = pcall(function() return ai:makeReply() end)
  if not ok then return { ok = false, error = "ai_failed:" .. tostring(reply) } end
  if reply == nil then return { ok = false, error = "ai_no_reply" } end
  local out = { ok = true, command = req.command, player_id = p.id, seat = p.seat,
                raw_type = type(reply), reason = "ltk_ai:makeReply" }
  if type(reply) == "string" then
    if reply == "" or reply == "__cancel" then out.kind = "cancel"
    else out.kind = "button"; out.button = reply end
  elseif type(reply) == "number" then
    out.kind = "choice"; out.value = reply
  elseif type(reply) == "table" then
    local card = reply.card
    if type(card) == "table" and card.skill then
      out.kind = "skill"; out.skill = card.skill
      local briefs = {}
      for _, cid in ipairs(card.subcards or {}) do briefs[#briefs + 1] = card_brief(Fk:getCardById(cid, true)) end
      out.cost_cards = briefs
    elseif type(card) == "number" then
      out.kind = "card"; out.card = card_brief(Fk:getCardById(card, true))
    elseif type(card) == "string" then
      out.kind = "choice"; out.value = card
    else
      out.kind = "table"
    end
    local tids, tseats = reply.targets or {}, {}
    for _, id in ipairs(tids) do
      for _, pl in ipairs(room.players or {}) do
        if pl.id == id then tseats[#tseats + 1] = pl.seat end
      end
    end
    out.targets = tids
    out.target_seats = tseats
    if reply.special_skill then out.skill = out.skill or reply.special_skill end
    if reply.button then out.kind = "button"; out.button = reply.button end
  end
  out.evidence = { frame = SVC.last_frame, command = req.command }
  return out
end

-- ---- 通用技能执行（识别 CONFIRMED 的 SKILL_USE：费用牌落位/消耗 → ltk 技能入口 → 正常结算）----
local find_card_anywhere

function SVC.force_skill(seat, skill_id, cost_specs, target_specs, evidence_frame)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  if evidence_frame then SVC.last_frame = evidence_frame end
  local p = player_by_seat(room, tonumber(seat) or seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  local skill = Fk.skills[skill_id]
  if not skill then return { ok = false, error = "unknown_skill" } end
  local function is_active(sk)
    return (type(sk.isInstanceOf) == "function" and
            (sk:isInstanceOf(ActiveSkill) or sk:isInstanceOf(ViewAsSkill)))
  end
  if not is_active(skill) then return { ok = false, error = "not_active_skill" } end
  local cost_ids, cost_briefs = {}, {}
  for _, spec in ipairs(cost_specs or {}) do
    local cid = find_card_anywhere(p, spec)
    if not cid then return { ok = false, error = "cost_card_not_found", cost = spec } end
    cost_ids[#cost_ids + 1] = cid
    cost_briefs[#cost_briefs + 1] = card_brief(Fk:getCardById(cid, true))
  end
  local target_players = {}
  for _, t in ipairs(target_specs or {}) do
    local tp = nil
    if type(t) == "number" then tp = player_by_seat(room, t)
    elseif type(t) == "table" then tp = player_by_seat(room, t.seat or t) end
    if tp then target_players[#target_players + 1] = tp end
  end
  local use_spec = { from = p, cards = cost_ids, tos = target_players, interaction_data = nil }
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  local ok, use_data = pcall(function() return skill:handleCostData(p, use_spec, { skillName = skill_id }) end)
  if not ok then
    SVC.trace_source = "SETUP"
    return { ok = false, error = "cost_failed:" .. tostring(use_data) }
  end
  local ok2, err = pcall(function() skill:onUse(room, use_data) end)
  if not ok2 then
    SVC.trace_source = "SETUP"
    return { ok = false, error = "onUse_failed:" .. tostring(err) }
  end
  local ok3, res = pcall(SVC.drive_to_boundary, room, 800, 900)
  SVC.trace_source = "SETUP"
  record_sim_event({ kind = "skill", skill = skill_id, skill_zh = Fk:translate(skill_id),
                     seat = p.seat, player_id = p.id,
                     cost_cards = cost_briefs, targets = target_players,
                     effect = use_data.cost_data and "cost_applied" or nil,
                     evidence_frame = SVC.last_frame, source = "CONFIRMED",
                     trace_source = "CONFIRMED",
                     engine_modelled = true, trace = "ENGINE_SKILL" })
  if not ok3 then return { ok = false, error = tostring(res) } end
  return { ok = true, skill = skill_id, cost_cards = cost_briefs,
           targets = target_players, step = res, state = SVC.export_state(nil) }
end

-- ---- 强制响应注入（识别确认的“打出【闪/杀/无懈】”直接进房间响应入口，不做玩家选择/AI）----
function SVC.force_respond(seat, card_spec, evidence_frame)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  if evidence_frame then SVC.last_frame = evidence_frame end
  local p = player_by_seat(room, tonumber(seat) or seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  local cid, how, pending = land_card_to_hand(room, p, card_spec)
  if not cid then return { ok = false, error = "card_not_placeable" } end
  local card = Fk:getCardById(cid)
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  local ok, err
  if type(room.responseCard) == "function" then
    ok, err = pcall(function() room:responseCard({ from = p, card = card }) end)
  else
    SVC.trace_source = "SETUP"
    return { ok = false, error = "no_response_entry" }
  end
  if not ok then
    SVC.trace_source = "SETUP"
    return { ok = false, error = tostring(err) }
  end
  local ok2, res = pcall(SVC.drive_to_boundary, room, 600, 800)
  SVC.trace_source = "SETUP"
  record_sim_event({ kind = "force_respond", seat = p.seat, player_id = p.id,
                     card = card_brief(card), placement = how, pending = pending,
                     evidence_frame = SVC.last_frame, source = "CONFIRMED",
                     trace_source = "CONFIRMED", trace_frame = SVC.last_frame })
  if not ok2 then return { ok = false, error = tostring(res) } end
  return { ok = true, landed = how, pending = pending, step = res, state = SVC.export_state(nil) }
end

-- ---- 强制结算注入（识别确认的牌直接用房间出牌入口结算，不做任何玩家选择/AI）----
function SVC.force_play(seat, card_spec, target_specs, evidence_frame, redirect)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  if evidence_frame then SVC.last_frame = evidence_frame end
  local p = player_by_seat(room, tonumber(seat) or seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  local cid, how, pending = land_card_to_hand(room, p, card_spec)
  if not cid then return { ok = false, error = "card_not_placeable" } end
  local target_players = {}
  for _, t in ipairs(target_specs or {}) do
    local tp = nil
    if type(t) == "number" then tp = player_by_seat(room, t)
    elseif type(t) == "table" then tp = player_by_seat(room, t.seat or t) end
    if tp then target_players[#target_players + 1] = tp end
  end
  local card = Fk:getCardById(cid)
  local use = { from = p, card = card, tos = target_players, extra_data = {} }
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  local ok, err
  if type(room.useCard) == "function" then
    ok, err = pcall(function() room:useCard(use) end)
  elseif type(room.useVirtualCard) == "function" then
    use.skill = "force_play"
    ok, err = pcall(function() room:useVirtualCard(use) end)
  else
    SVC.trace_source = "SETUP"
    return { ok = false, error = "no_use_card_entry" }
  end
  if not ok then
    SVC.trace_source = "SETUP"
    return { ok = false, error = tostring(err) }
  end
  local ok2, res = pcall(SVC.drive_to_boundary, room, 800, 900)
  SVC.trace_source = "SETUP"
  local red = redirect or {}
  record_sim_event({ kind = "force_play", seat = p.seat, player_id = p.id,
                     card = card_brief(card), targets = target_players, placement = how,
                     pending = pending, evidence_frame = SVC.last_frame, source = "CONFIRMED",
                     trace_source = "CONFIRMED", trace_frame = SVC.last_frame,
                     target_original = red.target_original, target_final = red.target_final,
                     redirect_skill = red.redirect_skill, cost_cards = red.cost_cards,
                     target_source = red.target_source,
                     engine_modelled = red.engine_modelled, trace = red.trace })
  if not ok2 then return { ok = false, error = tostring(res) } end
  return { ok = true, landed = how, pending = pending, step = res, state = SVC.export_state(nil) }
end

-- 任意区域按牌面找牌（装备区/判定区/手牌），用于技能费用（如流离弃置装备）
find_card_anywhere = function(p, spec)
  local zones = { Player.Hand, Player.Equip, Player.Judge }
  for _, zone in ipairs(zones) do
    for _, cid in ipairs(p:getCardIds(zone)) do
      local c = Fk:getCardById(cid, true)
      if card_matches_spec(c, spec) then return cid, zone end
    end
  end
  return nil, nil
end

-- ---- 流离：识别确认的“原目标→弃牌→新目标”在引擎里完整走技能请求 ----
function SVC.redirect_liuli(owner_seat, cost_spec, final_seat, max_rounds)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  local owner = player_by_seat(room, tonumber(owner_seat) or owner_seat)
  local final = player_by_seat(room, tonumber(final_seat) or final_seat)
  if not owner or not final then return { ok = false, error = "unknown_seat" } end
  local cid, zone = find_card_anywhere(owner, cost_spec)
  if not cid then return { ok = false, error = "cost_card_not_found" } end
  local maxr = max_rounds or 12
  local steps = 0
  for _ = 1, maxr do
    local fake = SVC.players_by_id[owner.id]
    if not fake or #fake._reqs == 0 then break end
    local req = table.remove(fake._reqs, 1)
    local cmd = req.command
    if cmd == "AskForSkillInvoke" or cmd == "AskForSkillInvokeTo" then
      table.insert(fake._replies, "1")
    elseif cmd == "AskForUseActiveSkill" or cmd == "AskForUseSkill" then
      queue_reply(fake, cmd, { card = { skill = "liuli", subcards = { cid } },
                               targets = { final.id }, special_skill = "liuli" })
    elseif cmd == "AskForCardChosen" or cmd == "AskForCardsChosen" then
      queue_reply(fake, cmd, { card = cid })
    elseif cmd == "AskForPlayerChosen" or cmd == "AskForTargets" or cmd == "AskForTarget" then
      queue_reply(fake, cmd, final.id)
    else
      table.insert(fake._replies, "__cancel")
    end
    steps = steps + 1
    local ok, res = pcall(SVC.drive_to_boundary, room, 300, 500)
    if not ok then return { ok = false, error = tostring(res), steps = steps } end
  end
  local fake = SVC.players_by_id[owner.id]
  local still = fake and #fake._reqs > 0 or false
  return { ok = true, steps = steps, cost_card_id = cid, cost_zone = zone,
           final_player_id = final.id, owner_player_id = owner.id, still_pending = still,
           state = SVC.export_state(nil) }
end
-- ---- 识别到对手/任意座位出牌：先落位手牌，再进结算 ----
function SVC.confirmed_play(seat, card_spec, target_specs, evidence_frame, max_steps, max_ms)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  if evidence_frame then SVC.last_frame = evidence_frame end
  local p = player_by_seat(room, tonumber(seat) or seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  -- 先确认模拟器正好在该座位等待“出牌/使用牌”请求；否则不落位、不结算，交回驱动侧（避免副作用）
  local fake = SVC.players_by_id[p.id]
  if not fake or #fake._reqs == 0 then
    local rec = record_correction("play_queued", p.seat, nil, card_spec,
      "模拟器当前无该座位待决策请求（未落位、未结算）", false, { pending = true })
    return { ok = false, error = "no_pending_request", correction = rec, state = SVC.export_state(nil) }
  end
  local req = fake._reqs[1]
  local PLAY_REQUESTS = { PlayCard = true, AskForUseCard = true }
  if not PLAY_REQUESTS[req.command] then
    local rec = record_correction("play_queued", p.seat, nil, card_spec,
      "模拟器当前请求为 " .. tostring(req.command) .. "（未落位、未结算）", false,
      { pending = true, command = req.command })
    return { ok = false, error = "unsupported_request", command = req.command, correction = rec, state = SVC.export_state(nil) }
  end
  local cid, how, pending = land_card_to_hand(room, p, card_spec)
  if not cid then
    local rec = record_pending("play", p.seat, card_spec, "牌面与未知槽都无法落位")
    return { ok = false, error = "card_not_placeable", pending = rec, state = SVC.export_state(nil) }
  end
  local target_ids = {}
  for _, t in ipairs(target_specs or {}) do
    local tp = nil
    if type(t) == "number" then tp = player_by_seat(room, t)
    elseif type(t) == "table" then tp = player_by_seat(room, t.seat or t) end
    if tp then target_ids[#target_ids + 1] = tp.id end
  end
  table.remove(fake._reqs, 1)
  queue_reply(fake, req.command, { card = cid, targets = target_ids })
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  record_sim_event({
    kind = "confirmed_play", seat = p.seat, player_id = p.id, card = card_brief(Fk:getCardById(cid, true)),
    card_spec = card_spec, targets = target_ids, placement = how, pending = pending,
    evidence_frame = SVC.last_frame, source = "CONFIRMED",
  })
  local ok, res = pcall(SVC.drive_to_boundary, room, max_steps or 3000, max_ms or 1000)
  SVC.trace_source = "SETUP"
  if not ok then
    record_correction("play_failed", p.seat, nil, tostring(res), "结算异常", false)
    return { ok = false, error = tostring(res), state = SVC.export_state(nil) }
  end
  return { ok = true, landed = how, pending = pending, card_id = cid, step = res,
           state = SVC.export_state(nil) }
end

-- ---- 识别到“打出【X】响应…”：落位后按 ReqResponseCard 的回复结构 {card=id,targets} 喂入 ----
function SVC.confirmed_respond(seat, card_spec, evidence_frame, max_steps, max_ms)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  if evidence_frame then SVC.last_frame = evidence_frame end
  local p = player_by_seat(room, tonumber(seat) or seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  local fake = SVC.players_by_id[p.id]
  if not fake or #fake._reqs == 0 then
    return { ok = false, error = "no_pending_request", state = SVC.export_state(nil) }
  end
  local req = fake._reqs[1]
  local RESPONSE_REQUESTS = { AskForResponseCard = true }
  if not RESPONSE_REQUESTS[req.command] then
    return { ok = false, error = "unsupported_request", command = req.command, state = SVC.export_state(nil) }
  end
  local cid, how, pending = land_card_to_hand(room, p, card_spec)
  if not cid then
    return { ok = false, error = "card_not_placeable", pending = record_pending("respond", p.seat, card_spec, "响应牌无法落位") }
  end
  table.remove(fake._reqs, 1)
  queue_reply(fake, req.command, { card = cid, targets = {} })
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  record_sim_event({ kind = "confirmed_respond", seat = p.seat, player_id = p.id,
                     card = card_brief(Fk:getCardById(cid, true)), placement = how, pending = pending,
                     evidence_frame = SVC.last_frame, source = "CONFIRMED" })
  local ok, res = pcall(SVC.drive_to_boundary, room, max_steps or 600, max_ms or 600)
  SVC.trace_source = "SETUP"
  if not ok then return { ok = false, error = tostring(res), state = SVC.export_state(nil) } end
  return { ok = true, landed = how, pending = pending, card_id = cid, step = res, state = SVC.export_state(nil) }
end

-- ---- 任意帧动态校正 ----
function SVC.set_state(patch)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  patch = patch or {}
  if patch.evidence_frame then SVC.last_frame = patch.evidence_frame end
  local clear_pending = patch.clear_pending and true or false
  if clear_pending then
    -- 再同步：清掉识别覆盖不到的过期子请求，只推进到下一个边界（不做任何玩家动作）
    for _, p2 in ipairs(room.players or {}) do
      local f2 = SVC.players_by_id[p2.id]
      if f2 then f2._reqs = {} end
    end
    pcall(SVC.drive_to_boundary, room, 600, 500)
  end
  local prev_trace = SVC.trace_source
  SVC.trace_source = "CORRECTED"
  SVC.trace_frame = SVC.last_frame
  local out = { ok = true, corrections = {}, pending = {} }
  local function player_of(seatkey)
    local s = tonumber(seatkey) or seatkey
    return player_by_seat(room, s)
  end

  -- 体力/上限/存活
  for seatkey, want in pairs(patch.players or {}) do
    local p = player_of(seatkey)
    if not p then
      out.corrections[#out.corrections + 1] = record_correction("unknown_seat", seatkey, nil, want, "seat 不存在", false)
    else
      local before = { hp = p.hp, max_hp = p.maxHp, alive = not p.dead }
      local new_hp = before.hp
      local new_max = before.max_hp
      local new_alive = before.alive
      if want.hp ~= nil then new_hp = math.max(0, math.floor(tonumber(want.hp) or before.hp)) end
      if want.max_hp ~= nil then new_max = math.max(1, math.floor(tonumber(want.max_hp) or before.max_hp)) end
      if want.alive ~= nil then new_alive = want.alive and true or false end
      if new_hp > new_max then new_hp = new_max end
      if new_hp ~= before.hp or new_max ~= before.max_hp or new_alive ~= before.alive then
        p.hp = new_hp
        p.maxHp = new_max
        p.dead = not new_alive
        if not new_alive then p.hp = 0 end
        out.corrections[#out.corrections + 1] = record_correction("hp", p.seat, before,
          { hp = p.hp, max_hp = p.maxHp, alive = not p.dead }, "识别事实覆盖（hp/alive）", true)
      end
    end
  end

  -- 手牌数（未知槽增减）/ 摸牌数
  for seatkey, specs in pairs(patch.hand_faces or {}) do
    local p = player_of(seatkey)
    if p then
      local rec = sync_player_zone(room, p, Player.Hand, specs, "hand_faces")
      if rec then out.corrections[#out.corrections + 1] = rec end
    end
  end
  for seatkey, want in pairs(patch.hand_count or {}) do
    local p = player_of(seatkey)
    if p then
      local res = adjust_hand_count(room, p, math.max(0, math.floor(tonumber(want) or 0)), "识别手牌数校正")
      if res.changed then out.corrections[#out.corrections + 1] = res.rec end
    end
  end
  for seatkey, want in pairs(patch.draw_count or {}) do
    local p = player_of(seatkey)
    if p then
      local n = math.max(0, math.floor(tonumber(want) or 0))
      local before = #p:getCardIds(Player.Hand)
      local drawn = {}
      for _ = 1, n do
        local id = room.draw_pile and room.draw_pile[#room.draw_pile]
        if not id then break end
        table.remove(room.draw_pile)
        p:addCards(Player.Hand, { id })
        room:setCardArea(id, Card.PlayerHand, p.id)
        drawn[#drawn + 1] = id
      end
      out.corrections[#out.corrections + 1] = record_correction("draw_count", p.seat, before,
        #p:getCardIds(Player.Hand), "识别摸牌数量校正（牌面未知，仅增未知槽）", true,
        { drawn_count = #drawn })
    end
  end

  -- reveal：识别确认的牌面落位
  for seatkey, specs in pairs(patch.reveal or {}) do
    local p = player_of(seatkey)
    if p then
      for _, spec in ipairs(specs) do
        local cid, how, pending = land_card_to_hand(room, p, spec)
        if cid and not pending then
          out.corrections[#out.corrections + 1] = record_correction("reveal", p.seat, nil, card_brief(Fk:getCardById(cid, true)),
            "识别确认牌面（" .. how .. "）", true, { card_id = cid, placement = how })
        else
          out.corrections[#out.corrections + 1] = record_pending("reveal", p.seat, spec, "牌池中无法唯一定位该牌面（保持未知）",
            { landed = how })
        end
      end
    end
  end

  -- 装备区 / 判定区
  for seatkey, specs in pairs(patch.equip or {}) do
    local p = player_of(seatkey)
    if p then out.corrections[#out.corrections + 1] = sync_player_zone(room, p, Player.Equip, specs, "equip") end
  end
  for seatkey, specs in pairs(patch.judge or {}) do
    local p = player_of(seatkey)
    if p then out.corrections[#out.corrections + 1] = sync_player_zone(room, p, Player.Judge, specs, "judge") end
  end

  -- 当前回合 / 阶段
  if patch.turn ~= nil then
    local p = player_of(patch.turn)
    if p and room.current ~= p then
      local before = room.current and room.current.seat or nil
      room:setCurrent(p)
      out.corrections[#out.corrections + 1] = record_correction("turn", p.seat, before, p.seat, "识别当前回合", true)
    end
  end
  if patch.phase ~= nil then
    local name = tostring(patch.phase):upper()
    local num = PHASE_BY_NAME[name]
    local cur = room.current
    if num and cur then
      local before = cur.phase
      if before ~= num then
        cur.phase = num
        out.corrections[#out.corrections + 1] = record_correction("phase", cur.seat, before, num, "识别阶段", true,
          { phase_name = name })
      end
    else
      out.corrections[#out.corrections + 1] = record_correction("phase", cur and cur.seat or nil, nil, name,
        "未知阶段名或当前无回合角色", false)
    end
  end

  -- 牌堆 / 弃牌堆计数（顺序未知，模拟器自行取牌）
  if patch.draw_pile_count ~= nil then
    local want = math.max(0, math.floor(tonumber(patch.draw_pile_count) or 0))
    local before = #(room.draw_pile or {})
    if want < before then
      for _ = 1, before - want do
        local id = table.remove(room.draw_pile)
        if not id then break end
        room:setCardArea(id, Card.Void, nil)
        table.insert(room.void, id)
      end
    elseif want > before then
      for _ = 1, want - before do
        local id = #(room.discard_pile or {}) > 0 and table.remove(room.discard_pile) or nil
        if not id then break end
        room:setCardArea(id, Card.DrawPile, nil)
        table.insert(room.draw_pile, id)
      end
    end
    out.corrections[#out.corrections + 1] = record_correction("draw_pile_count", nil, before, #(room.draw_pile or {}),
      "识别牌堆数量校正（顺序保持未知）", true)
  end
  if patch.discard_pile_count ~= nil then
    local want = math.max(0, math.floor(tonumber(patch.discard_pile_count) or 0))
    local before = #(room.discard_pile or {})
    if want < before then
      for _ = 1, before - want do
        local id = table.remove(room.discard_pile)
        if not id then break end
        room:setCardArea(id, Card.Void, nil)
        table.insert(room.void, id)
      end
    elseif want > before then
      for _ = 1, want - before do
        local id = #(room.draw_pile or {}) > 0 and table.remove(room.draw_pile) or nil
        if not id then break end
        room:setCardArea(id, Card.DiscardPile, nil)
        table.insert(room.discard_pile, id)
      end
    end
    out.corrections[#out.corrections + 1] = record_correction("discard_pile_count", nil, before, #(room.discard_pile or {}),
      "识别弃牌堆数量校正", true)
  end

  out.pending = SVC.shadow_pending
  out.state = SVC.export_state(nil)
  out.resync = clear_pending
  SVC.trace_source = prev_trace
  return out
end

function SVC.export_events(params)
  params = params or {}
  local since = tonumber(params.since) or 0
  local events = {}
  local n = #SVC.sim_events
  local cost_types = { ["#LoseHP"] = true, ["#LoseHp"] = true, ["#DiscardCard"] = true,
                       ["#DiscardCards"] = true, ["#LoseMaxHp"] = true, ["#LoseMaxHP"] = true }
  local effect_types = { ["#Damage"] = true, ["#DamageWithNoFrom"] = true, ["#LoseHP"] = true,
                         ["#HealHP"] = true, ["#EnterDying"] = true, ["#KillPlayer"] = true,
                         ["#KillPlayerWithNoKiller"] = true, ["#RecoverHp"] = true }
  for i, ev0 in ipairs(SVC.sim_events) do
    if (ev0.seq or 0) > since then
      -- 复制后再补充“技能窗口”（费用/效果），不改动已存事件
      local ev = {}
      for k, v in pairs(ev0) do ev[k] = v end
      if ev.kind == "skill" then
        local cost, effects = {}, {}
        local actor = ev.from
        for j = math.max(1, i - 8), i - 1 do
          local p = SVC.sim_events[j]
          if p.kind == "skill" then break end
          if p.kind == "game_log" and p.from == actor and cost_types[p.log_type] then
            cost[#cost + 1] = { type = p.log_type, arg = p.arg, arg_zh = p.arg_zh, from = p.from, to = p.to }
          end
        end
        for j = i + 1, math.min(n, i + 10) do
          local p = SVC.sim_events[j]
          if p.kind == "skill" or p.kind == "confirmed_play" then break end
          if p.kind == "game_log" and effect_types[p.log_type] then
            effects[#effects + 1] = {
              type = p.log_type, from = p.from, to = p.to, arg = p.arg, arg2 = p.arg2, arg_zh = p.arg_zh,
            }
          end
        end
        ev.cost_window = cost
        ev.effects_window = effects
        if (not ev.cost or #ev.cost == 0) and #cost > 0 then ev.cost = cost end
      end
      events[#events + 1] = ev
    end
  end
  return {
    ok = true, events = events, seq = SVC.event_seq,
    corrections = SVC.corrections, pending = SVC.shadow_pending,
    correction_count = #SVC.corrections, pending_count = #SVC.shadow_pending,
  }
end

-- 用 ltk 自带 AI 回答某假玩家队列里的待决策请求（用于引擎 draw 触发时自动处理可选技能询问）
local function ai_answer_pending(room, fake, player, max_n)
  local answered = 0
  for _ = 1, max_n or 4 do
    if #fake._reqs == 0 then break end
    local req = table.remove(fake._reqs, 1)
    local reply
    if player.ai then
      player.ai.command = req.command
      player.ai.data = req.decoded
      local ok, r = pcall(function() return player.ai:makeReply() end)
      if ok then reply = r end
    end
    if reply == nil then reply = "__cancel" end
    if type(reply) == "string" and reply == "" then reply = "__cancel" end
    table.insert(fake._replies, type(reply) == "table" and cbor.encode(reply) or reply)
    answered = answered + 1
    pcall(SVC.drive_to_boundary, room, 200, 200)
  end
  return answered
end

-- 识别“摸了 N 张牌”：改走引擎 draw 流程，触发摸牌类技能（如周瑜【英姿】）
-- 顺序：fk.DrawNCards 触发器（可选技能用 ltk AI 自动应答）→ room:drawCards(data.n) → fk.AfterDrawNCards
function SVC.engine_draw(params)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  params = params or {}
  if params.evidence_frame then SVC.last_frame = params.evidence_frame end
  local p = player_by_seat(room, tonumber(params.seat) or params.seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  local fake = SVC.players_by_id[p.id]
  local base = math.max(0, math.floor(tonumber(params.n) or 2))
  local before = #p:getCardIds(Player.Hand)
  -- 用 ltk 的 DrawNCardsData 数据类（技能触发器会读写 data.n / data.phase 等字段）
  local data
  if type(DrawNCardsData) == "table" and DrawNCardsData.new then
    data = DrawNCardsData:new{ n = base }
  else
    data = { n = base }
  end
  local prev_room = RoomInstance
  RoomInstance = room
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  local t0 = os.clock()
  -- 摸牌触发（英姿等）可能弹出可选技能请求；若玩家处于 Online（等我们回复）会同步轮询到超时
  -- （实测 14s）。这里临时切到 Trust 让 ltk 自带 AI 立即作答，触发完再恢复状态，避免阻塞。
  local prev_fake_state = fake and fake.state or nil
  if fake then fake.state = fk.Player_Trust end
  local trig_ok, trig_err = pcall(function() room.logic:trigger(fk.DrawNCards, p, data) end)
  if fake and prev_fake_state ~= nil then fake.state = prev_fake_state end
  local t1 = os.clock()
  local answered = 0   -- live 语义下不再替玩家回答既有 pending（保持 0）
  local t2 = os.clock()
  local engine_n = data.n
  local drew = 0
  if trig_ok and type(engine_n) == "number" and engine_n > 0 then
    local before_draw = #p:getCardIds(Player.Hand)
    -- 直接发牌（room:drawCards 是 logic 事件包装，在 dispatch 上下文调用会因 currentRoom 失效报错）
    for _ = 1, engine_n do
      local id = room.draw_pile and room.draw_pile[#room.draw_pile]
      if not id then break end
      table.remove(room.draw_pile)
      p:addCards(Player.Hand, { id })
      room:setCardArea(id, Card.PlayerHand, p.id)
    end
    drew = #p:getCardIds(Player.Hand) - before_draw  -- 以实际手牌增量计（引擎触发可能改数）
    pcall(function() room.logic:trigger(fk.AfterDrawNCards, p, data) end)
  end
  RoomInstance = prev_room
  local after = #p:getCardIds(Player.Hand)
  local rec = record_correction("engine_draw", p.seat, before, after,
    "识别摸牌改走引擎 draw 流程（触发摸牌类技能）", trig_ok,
    { requested = base, engine_n = type(engine_n) == "number" and engine_n or nil, drew = drew,
      auto_answered = answered, trigger_error = (not trig_ok) and tostring(trig_err) or nil,
      draw_error = draw_error })
  local t3 = os.clock()
  local step = nil
  if trig_ok then
    local ok, res = pcall(SVC.drive_to_boundary, room, params.max_steps or 600, params.max_ms or 500)
    step = ok and res or { error = tostring(res) }
  end
  SVC.trace_source = "SETUP"
  local t4 = os.clock()
  local timings = { trigger_ms = (t1 - t0) * 1000, autoanswer_ms = (t2 - t1) * 1000,
                    draw_ms = (t3 - t2) * 1000, drive_ms = (t4 - t3) * 1000, total_ms = (t4 - t0) * 1000 }
  return { ok = trig_ok, requested = base, engine_n = type(engine_n) == "number" and engine_n or nil,
           drew = drew, hand_before = before, hand_after = after, trigger_ok = trig_ok,
           auto_answered = answered, draw_error = draw_error, timings = timings,
           trigger_error = (not trig_ok) and tostring(trig_err) or nil, step = step,
           correction = rec, state = SVC.export_state(nil) }
end

-- 选将：接受 fk 武将 id 或中文名（含“界限/火界/界典韦”这类模板 id 的末段）
SVC.resolve_generals = function(params)
  local list = params.generals
  if (not list or #list == 0) and type(params.general_names) == "table" then list = params.general_names end
  if not list or #list == 0 then return end
  if not SVC.general_name_map then
    SVC.general_name_map = {}
    for gid in pairs(Fk.generals) do
      local zh = Fk:translate(gid)
      if zh and zh ~= "" then SVC.general_name_map[zh] = gid end
    end
  end
  local ids = {}
  for _, g in ipairs(list) do
    local gid = nil
    if type(g) == "string" then
      if Fk.generals[g] then
        gid = g
      else
        gid = SVC.general_name_map[g]
        if not gid then
          local tail = g:match("([^/]+)$")
          if tail then gid = SVC.general_name_map[tail] end
        end
      end
    end
    ids[#ids + 1] = gid or g
  end
  params.generals = ids
end

function SVC.list_generals(params)
  local out = {}
  for gid, g in pairs(Fk.generals) do
    local skills = {}
    for _, sk in ipairs(g:getSkillNameList(true, false) or {}) do
      skills[#skills + 1] = { id = sk, name = Fk:translate(sk) }
    end
    out[#out + 1] = { id = gid, name = Fk:translate(gid), package = g.package and g.package.name, skills = skills }
  end
  table.sort(out, function(a, b) return a.id < b.id end)
  return { ok = true, generals = out }
end

-- ============ dispatch ============
local handlers = {}
handlers.ping = function(params) return { ok = true, lua = _VERSION, mode = Fk.game_modes["m_2v2_mode"] ~= nil } end
handlers.new_match = function(params) return SVC.new_match(params) end
handlers.import_full_state = function(params) return SVC.import_full_state(params.state or {}) end
handlers.legal_actions = function(params) return SVC.legal_actions(params.seat) end
handlers.apply = function(params)
  return SVC.apply(params.seat, params.action or {}, params.max_steps, params.max_ms)
end
handlers.observe = function(params) return SVC.observe(params.seat, params.full) end
handlers.export_log = function(params) return SVC.export_log() end
handlers.export_replay = function(params)
  return { ok = true, seed = SVC.config.seed, log = SVC.log, state = SVC.export_state(nil) }
end
handlers.digest = function(params) return { ok = true, payload = SVC.digest_payload() } end
-- 影子对局：任意帧动态校正 / 识别出牌 / 模拟事件与校正导出
handlers.set_state = function(params) return SVC.set_state(params.patch or params) end
-- 识别确认的“转化技出牌”（如武圣红牌当杀/龙胆闪当杀）：
-- 把费用牌按牌面落入手牌，然后以 skill+subcards 的形式回复当前出牌请求。
function SVC.play_view_as(seat, skill_id, cost_specs, target_specs, evidence_frame)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  if evidence_frame then SVC.last_frame = evidence_frame end
  local p = player_by_seat(room, tonumber(seat) or seat)
  if not p then return { ok = false, error = "unknown_seat" } end
  local fake = SVC.players_by_id[p.id]
  if not fake or #fake._reqs == 0 then
    return { ok = false, error = "no_pending_request", state = SVC.export_state(nil) }
  end
  local req = fake._reqs[1]
  local PLAY_REQUESTS = { PlayCard = true, AskForUseCard = true }
  if not PLAY_REQUESTS[req.command] then
    return { ok = false, error = "unsupported_request", command = req.command }
  end
  local cost_ids = {}
  for _, spec in ipairs(cost_specs or {}) do
    local cid = find_card_anywhere(p, spec)
    if not cid then return { ok = false, error = "cost_card_not_found", cost = spec } end
    cost_ids[#cost_ids + 1] = cid
  end
  if #cost_ids == 0 then return { ok = false, error = "no_cost_cards" } end
  local target_ids = {}
  for _, t in ipairs(target_specs or {}) do
    local tp = nil
    if type(t) == "number" then tp = player_by_seat(room, t)
    elseif type(t) == "table" then tp = player_by_seat(room, t.seat or t) end
    if tp then target_ids[#target_ids + 1] = tp.id end
  end
  table.remove(fake._reqs, 1)
  queue_reply(fake, req.command, { card = { skill = skill_id, subcards = cost_ids },
                                   targets = target_ids })
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  record_sim_event({ kind = "view_as", seat = p.seat, player_id = p.id,
                     skill = skill_id, cost_cards = cost_ids,
                     targets = target_ids, evidence_frame = SVC.last_frame,
                     source = "CONFIRMED" })
  local ok, res = pcall(SVC.drive_to_boundary, room, 800, 900)
  SVC.trace_source = "SETUP"
  if not ok then return { ok = false, error = tostring(res) } end
  return { ok = true, step = res, state = SVC.export_state(nil) }
end

handlers.play_view_as = function(params)
  return SVC.play_view_as(params.seat, params.skill, params.cost_cards or {},
                          params.targets or {}, params.evidence_frame)
end

handlers.confirmed_play = function(params)
  return SVC.confirmed_play(params.seat, params.card, params.targets or params.target_seats,
                            params.evidence_frame, params.max_steps, params.max_ms)
end
handlers.export_events = function(params) return SVC.export_events(params) end
handlers.confirmed_respond = function(params)
  return SVC.confirmed_respond(params.seat, params.card, params.evidence_frame,
                               params.max_steps, params.max_ms)
end
handlers.engine_draw = function(params) return SVC.engine_draw(params) end
-- ---- 当前待决策请求完整描述（供识别侧对齐 subrequest；不泄漏对手手牌）----
local function describe_pending(fake)
  if not fake or #fake._reqs == 0 then return nil end
  local req = fake._reqs[1]
  local p = req.player or fake.player
  if not p then
    for _, pl in ipairs((SVC.room and SVC.room.players) or {}) do
      if SVC.players_by_id[pl.id] == fake then p = pl; break end
    end
  end
  local decoded = sanitize(req.decoded, 0, 2)
  local prompt = nil
  pcall(function()
    if req.scene and req.scene.getPrompt then prompt = req.scene:getPrompt() end
  end)
  local kind = "choice"
  local cmd = req.command or ""
  if cmd == "AskForCardChosen" or cmd == "AskForCardsChosen" then kind = "card"
  elseif cmd == "AskForUseCard" or cmd == "PlayCard" then kind = "card"
  elseif cmd == "AskForResponseCard" then kind = "card"
  elseif cmd == "AskForChoice" or cmd == "AskForChoiceString" then kind = "choice"
  elseif cmd == "AskForSkillInvoke" or cmd == "AskForUseActiveSkill" then kind = "skill"
  elseif cmd == "AskForSkillTarget" or cmd == "AskForTargets" then kind = "targets"
  elseif cmd == "AskForButton" or cmd == "AskForUI" then kind = "button"
  end
  return { pending = true, player_id = p and p.id or nil, seat = p and p.seat or nil,
           command = cmd, prompt = prompt, data = decoded,
           required = { kind = kind, buttons = { "OK", "Cancel", "End" } } }
end
handlers.pending_request = function(params)
  local room = SVC.room
  if not room then return { pending = false, error = "no_match" } end
  local out = {}
  for _, p in ipairs(room.players or {}) do
    local f = SVC.players_by_id[p.id]
    local d = describe_pending(f)
    if d then out[#out + 1] = d end
  end
  return { pending = #out > 0, requests = out, request = out[1] }
end

-- ---- 识别侧子请求输入（task-17 输出格式）：card/skill/choice/button/cancel ----
function SVC.submit_input(seat, input)
  local room = SVC.room
  if not room then return { ok = false, error = "no_match" } end
  local fake, player = nil, nil
  for _, p in ipairs(room.players or {}) do
    local f = SVC.players_by_id[p.id]
    if f and #f._reqs > 0 then
      if seat == nil or p.seat == tonumber(seat) then fake, player = f, p break end
    end
  end
  if not fake then return { ok = false, error = "no_pending_request" } end
  local req = table.remove(fake._reqs, 1)
  local reply = input.reply
  local ok, err
  if reply == "cancel" then
    table.insert(fake._replies, "__cancel")
    ok = true
  elseif reply == "card" then
    local cid, how, pending = land_card_to_hand(room, player, input.card or {})
    if not cid then
      table.insert(fake._reqs, 1, req)
      return { ok = false, error = "card_not_placeable" }
    end
    local tids = {}
    for _, t in ipairs(input.targets or {}) do
      local tp = player_by_seat(room, tonumber(t) or t)
      if tp then tids[#tids + 1] = tp.id end
    end
    queue_reply(fake, req.command, { card = cid, targets = tids })
    ok, err = true, nil
  elseif reply == "skill" then
    local tids = {}
    for _, t in ipairs(input.targets or {}) do
      local tp = player_by_seat(room, tonumber(t) or t)
      if tp then tids[#tids + 1] = tp.id end
    end
    queue_reply(fake, req.command, { card = { skill = input.skill, subcards = input.cards or {} },
                                     targets = tids })
    ok = true
  elseif reply == "choice" or reply == "button" then
    queue_reply(fake, req.command, input.value)
    ok = true
  else
    table.insert(fake._reqs, 1, req)
    return { ok = false, error = "unknown_reply:" .. tostring(reply) }
  end
  if not ok then
    table.insert(fake._reqs, 1, req)
    return { ok = false, error = err or "submit_failed" }
  end
  SVC.trace_source = "CONFIRMED"
  SVC.trace_frame = SVC.last_frame
  local ok2, res = pcall(SVC.drive_to_boundary, room, 600, 500)
  SVC.trace_source = "SETUP"
  if not ok2 then return { ok = false, error = tostring(res) } end
  return { ok = true, command = req.command, step = res, state = SVC.export_state(nil) }
end
handlers.submit_input = function(params) return SVC.submit_input(params.seat, params.input or {}) end
handlers.abort_pending = function(params) return SVC.abort_pending(params.seat, params.max_rounds, params.end_turn) end
handlers.force_respond = function(params)
  return SVC.force_respond(params.seat, params.card, params.evidence_frame)
end
handlers.redirect_liuli = function(params)
  return SVC.redirect_liuli(params.owner_seat, params.cost_card, params.final_seat,
                            params.max_rounds)
end
handlers.force_skill = function(params)
  return SVC.force_skill(params.seat, params.skill, params.cost_cards or {},
                         params.targets or {}, params.evidence_frame)
end
handlers.suggest_action = function(params) return SVC.suggest_action(params.seat) end
handlers.force_play = function(params)
  return SVC.force_play(params.seat, params.card, params.targets or {}, params.evidence_frame,
                        params.redirect)
end

handlers.mark_frame = function(params)
  SVC.last_frame = params.frame
  return { ok = true, frame = SVC.last_frame }
end

function SVC.export_deck_faces()
  local faces = {}
  for _, card in ipairs(Fk.cards or {}) do
    if card.id and card.name then
      faces[#faces + 1] = { name = card.name, suit = card.suit, number = card.number }
    end
  end
  return { ok = true, faces = faces }
end

handlers.export_deck_faces = function(params) return SVC.export_deck_faces() end

function SVC.export_match_deck()
  local faces = {}
  for _, cid in ipairs(SVC.deck_snapshot or {}) do
    local card = Fk:getCardById(cid, true)
    if card then
      faces[#faces + 1] = { name = card.name, suit = card.suit, number = card.number }
    end
  end
  return { ok = true, faces = faces }
end

handlers.export_match_deck = function(params) return SVC.export_match_deck() end
handlers.list_generals = function(params) return SVC.list_generals(params) end

function __svc_dispatch()
  local input = json.decode(__SVC_IN or "{}")
  local method = input.method
  local fn = handlers[method]
  if not fn then return safe_json({ ok = false, error = "unknown_method:" .. tostring(method) }) end
  -- 多数 ltk API 通过 Fk:currentRoom() 工作；服务侧在 dispatch 期间设置 RoomInstance
  local prev_room = RoomInstance
  if SVC.room then RoomInstance = SVC.room end
  local ok, result = pcall(fn, input.params or {})
  RoomInstance = prev_room
  if not ok then return safe_json({ ok = false, error = tostring(result) }) end
  return safe_json(result)
end

-- 供 Node 在加载完成后查询
__SVC_READY = true
print("[svc] ltk service ready; m_2v2_mode=" .. tostring(Fk.game_modes["m_2v2_mode"] ~= nil))
