-- 新月杀 ltk headless 探针 stage: room-run
-- 目标：用纯 Lua 假 C++ Room / ServerPlayer 顶替 SWIG 绑定，真正驱动 ltk 的 Room:resume 主协程，
--       观察一局（身份局 aaa_role_mode）能推进到哪一步、第一个无法越过的依赖点是什么。
-- 约定：本文件由 run_ltk.mjs 在 freekill.lua 加载成功后 doString 执行（共享同一 Lua VM）。

local Room = require "ltk.server.room"

-- C++ 侧 fk.Player_* 枚举（src/swig 对外暴露的常量）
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

-- 统计/诊断
local stats = {
  requests = {},
  notifies = {},
  resumes = 0,
  replies = 0,
}
local function bump(t, k)
  t[k] = (t[k] or 0) + 1
end

local function makeFakePlayer(id)
  local p = {
    id = id,
    state = fk.Player_Trust, -- 托管：让 ltk 自己的 SmartAI 接管，无需人类回复
    _thinking = false,
    _died = false,
  }
  function p:getId() return self.id end
  function p:setId(v) self.id = v end
  function p:getScreenName() return "probe_" .. tostring(self.id) end
  function p:getAvatar() return "guojia" end
  function p:getState() return self.state end
  function p:setState(s) self.state = s end
  function p:doRequest(command, data, timeout, timestamp)
    bump(stats.requests, command)
  end
  function p:waitForReply(timeout)
    stats.replies = stats.replies + 1
    return "__notready"
  end
  function p:doNotify(command, data)
    bump(stats.notifies, command)
  end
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

local settings = cbor.encode {
  enableFreeAssign = false,
  enableDeputy = false,
  enableObserverViewCard = false,
  gameMode = "aaa_role_mode",
  disabledPack = {},
  generalNum = 3,
  generalTimeout = 10, -- ltk/init.lua 的 ui_settings 默认项；缺它会令 Request.timeout=nil
  luckTime = 0,
  password = "",
  disabledGenerals = {},
}

local players = {}
for i = 1, 4 do players[i] = makeFakePlayer(i) end

local fakeRoom = {
  id = 1,
  owner = players[1],
  observers = makeQList {},
  timeout = 15,
}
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

print("[room-run] constructing Room ...")
local room = Room:new(fakeRoom)
RoomInstance = room

local maxResumes = 400 -- freekill.lua 已把 os 换成受限表（无 getenv），常量写死
local over = false
local ok, err = xpcall(function()
  room:resume() -- 创建主协程并第一次 resume
  for i = 1, maxResumes do
    stats.resumes = i
    local finished, rest = room:resume()
    if (i % 20) == 0 or finished then
      print(string.format("[room-run] resume#%d finished=%s rest=%s game_started=%s game_finished=%s players=%d",
        i, tostring(finished), tostring(rest), tostring(room.game_started), tostring(room.game_finished), #room.players))
    end
    if finished then
      over = true
      break
    end
  end
end, function(e) return tostring(e) .. "\n" .. debug.traceback("", 2) end)

RoomInstance = nil

if not ok then
  print("[room-run] FAIL: " .. tostring(err))
else
  print(string.format("[room-run] DONE over=%s resumes=%d game_started=%s game_finished=%s alive=%d",
    tostring(over), stats.resumes, tostring(room.game_started), tostring(room.game_finished),
    #table.filter(room.players, function(p) return p:isAlive() end)))
end

-- 请求/通知统计
local function topLines(t, n)
  local keys = {}
  for k in pairs(t) do keys[#keys + 1] = k end
  table.sort(keys, function(a, b) return t[a] > t[b] end)
  local out = {}
  for i = 1, math.min(n, #keys) do
    out[#out + 1] = string.format("%s=%d", tostring(keys[i]), t[keys[i]])
  end
  return table.concat(out, ", ")
end
print("[room-run] requests: " .. topLines(stats.requests, 20))
print("[room-run] notifies: " .. topLines(stats.notifies, 20))
print("[room-run] waitForReply calls: " .. tostring(stats.replies))

return ok and "OK" or "FAIL"
