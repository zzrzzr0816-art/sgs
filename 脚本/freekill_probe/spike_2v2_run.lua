-- 新月杀 ltk headless 探针 stage: 2v2（gamemode 扩展包 m_2v2_mode）
-- 目标：用纯 Lua 假 C++ Room / ServerPlayer 顶替 SWIG 绑定，实际跑起 4 人 2v2（忠-反-反-忠）。
-- 约定：由 run_ltk.mjs 在 freekill.lua + scheduler 加载成功后 doString 执行（共享同一 Lua VM）。
-- 假玩家设为 Player_Trust：请求走 AI 分支，AI 返回 __cancel 后由 Request._finish 回落到
-- 各 Request 的 default_reply（小游戏 default_choice），从而在无客户端 UI 下推进 BP/选将。

local Room = require "ltk.server.room"

fk.Player_Invalid = 0
fk.Player_Online = 1
fk.Player_Trust = 2
fk.Player_Run = 3
fk.Player_Leave = 4
fk.Player_Robot = 5
fk.Player_Offline = 6

local function makeQList(arr)
  return setmetatable(arr, {
    __index = {
      length = function(self) return #self end,
      at = function(self, i) return self[i + 1] end,
    },
  })
end

local stats = { requests = {}, notifies = {}, resumes = 0, replies = 0, critical = 0 }
local function bump(t, k) t[k] = (t[k] or 0) + 1 end

-- 统计 qCritical（上游断言/异常在本 probe 里被 Pcall 吞掉，必须显式计数）
local _qc = fk.qCritical
fk.qCritical = function(msg, ...)
  stats.critical = stats.critical + 1
  return _qc(msg, ...)
end

local function makeFakePlayer(id)
  local p = { id = id, state = fk.Player_Trust, _thinking = false, _died = false }
  function p:getId() return self.id end
  function p:setId(v) self.id = v end
  function p:getScreenName() return self.screenName or ("probe2v2_" .. tostring(self.id)) end
  function p:setScreenName(n) self.screenName = n end
  function p:getAvatar() return "guojia" end
  function p:getState() return self.state end
  function p:setState(s) self.state = s end
  function p:doRequest(command, data, timeout, timestamp) bump(stats.requests, command) end
  function p:waitForReply(timeout) stats.replies = stats.replies + 1; return "__notready" end
  function p:doNotify(command, data) bump(stats.notifies, command) end
  function p:thinking() return self._thinking end
  function p:setThinking(t) self._thinking = t end
  function p:getGameData() return makeQList { 0, 0, 0 } end
  function p:setGameData(total, win, run) end
  function p:isDied() return self._died end
  function p:setDied(d) self._died = d end
  function p:emitKick() end
  function p:getTotalGameTime() return 0 end
  function p:addTotalGameTime(x) end
  return p
end

-- settings：模拟客户端创建房间时提交的配置（game_mode = m_2v2_mode）
-- __FK_PROBE_2V2_BP / __FK_PROBE_2V2_DUEL 由驱动按环境变量注入
local useBP = __FK_PROBE_2V2_BP == true
local useDuel = __FK_PROBE_2V2_DUEL == true
print(string.format("[2v2] config: BP=%s DUEL=%s", tostring(useBP), tostring(useDuel)))
local settings = cbor.encode {
  gameMode = "m_2v2_mode",
  playerNum = useDuel and 2 or 4,
  enableFreeAssign = false,
  enableDeputy = false,
  enableObserverViewCard = false,
  generalNum = 3,
  generalTimeout = 10,
  luckTime = 0,
  password = "",
  disabledPack = {},
  disabledGenerals = {},
  timeout = 15,
  disableSameConvert = false,
  bpObserverViewPick = false,
  enable2v2BP = useBP,      -- 十周年禁将 BP：2v2_bp + 2v2_reserve + 2v2_sel 三段小游戏
  enable2v2Duel = useDuel,  -- 统率 2 人模式（一控二）
  enableLimitFeiyang = false,
  bpGeneralNum = 24,
  bpBanNum = 2,
  bpReserveNum = 5,
  bpTimeout = 15,
  _game = { enableDeputy = false, generalTimeout = 10, luckTime = 0, timeoutAsGeneralTimeout = false },
  _mode = { enable2v2BP = useBP, enable2v2Duel = useDuel },
}

local players = {}
-- 统率（一控二）模式需要 2 名真人 + 由 room:summonPlayer 召唤的 2 名 NPC（C++ 侧 addNpc）；
-- 4 人模式直接 4 名假 C++ 玩家。
local fakeCount = useDuel and 2 or 4
for i = 1, fakeCount do players[i] = makeFakePlayer(i) end

local fakeRoom = { id = 1, owner = players[1], observers = makeQList {}, timeout = 15 }
-- 统率（一控二）需要 C++ Room::addNpc 为真人召唤 NPC；这里返回 id 为负的假 C++ 玩家
local npcSeq = 0
function fakeRoom:addNpc()
  npcSeq = npcSeq + 1
  local npc = makeFakePlayer(-1 - npcSeq)
  npc:setScreenName("probe_npc_" .. tostring(npcSeq))
  return npc
end
function fakeRoom:removeNpc(p) end
function fakeRoom:getId() return self.id end
function fakeRoom:getPlayers() return makeQList(players) end
function fakeRoom:getOwner() return self.owner end
function fakeRoom:getObservers() return self.observers end
function fakeRoom:hasObserver(p) return false end
function fakeRoom:getTimeout() return self.timeout end
function fakeRoom:delay(ms) end
function fakeRoom:updatePlayerWinRate(id, mode, role, result) end
function fakeRoom:updateGeneralWinRate(general, mode, role, result) end
function fakeRoom:gameOver() end
function fakeRoom:setRequestTimer(ms) end
function fakeRoom:destroyRequestTimer() end
function fakeRoom:increaseRefCount() end
function fakeRoom:decreaseRefCount() end
function fakeRoom:getSessionId() return 0 end
function fakeRoom:getSessionData() return "{}" end
function fakeRoom:setSessionData(s) end
function fakeRoom:settings() return settings end

print("[2v2] constructing Room with gameMode=m_2v2_mode ...")
local room = Room:new(fakeRoom)
RoomInstance = room

local maxResumes = 500
local over = false
local ok, err = xpcall(function()
  room:resume()
  for i = 1, maxResumes do
    stats.resumes = i
    local finished, rest = room:resume()
    if (i % 25) == 0 or finished then
      local alive = 0
      for _, p in ipairs(room.players) do if p:isAlive() then alive = alive + 1 end end
      print(string.format("[2v2] resume#%d finished=%s rest=%s started=%s finished_flag=%s players=%d alive=%d critical=%d",
        i, tostring(finished), tostring(rest), tostring(room.game_started), tostring(room.game_finished),
        #room.players, alive, stats.critical))
    end
    if finished then over = true; break end
  end
end, function(e) return tostring(e) .. "\n" .. debug.traceback("", 2) end)

RoomInstance = nil

local roleLine = {}
for _, p in ipairs(room.players or {}) do
  roleLine[#roleLine + 1] = string.format("id=%s seat=%s role=%s general=%s hp=%s/%s dead=%s",
    tostring(p.id), tostring(p.seat), tostring(p.role), tostring(p.general),
    tostring(p.hp), tostring(p.maxHp), tostring(p.dead))
end
print("[2v2] final players: " .. table.concat(roleLine, " | "))

if not ok then
  print("[2v2] FAIL: " .. tostring(err))
else
  local alive = 0
  for _, p in ipairs(room.players) do if p:isAlive() then alive = alive + 1 end end
  print(string.format("[2v2] DONE over=%s resumes=%d started=%s finished=%s players=%d alive=%d critical=%d",
    tostring(over), stats.resumes, tostring(room.game_started), tostring(room.game_finished),
    #room.players, alive, stats.critical))
end

local function topLines(t, n)
  local keys = {}
  for k in pairs(t) do keys[#keys + 1] = k end
  table.sort(keys, function(a, b) return t[a] > t[b] end)
  local out = {}
  for i = 1, math.min(n, #keys) do out[#out + 1] = string.format("%s=%d", tostring(keys[i]), t[keys[i]]) end
  return table.concat(out, ", ")
end
print("[2v2] requests: " .. topLines(stats.requests, 20))
print("[2v2] notifies: " .. topLines(stats.notifies, 20))
print("[2v2] waitForReply calls: " .. tostring(stats.replies))

return ok and "OK" or "FAIL"
