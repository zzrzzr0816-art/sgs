-- 2v2 请求形态探测（只读环境）：加载 gamemode 后建 4 人局，用托管假玩家让 AI 应答，
-- 但拦截 doRequest 记录 command + 解码后的 data（前 N 条），用于设计 ltk引擎 的 legal_actions/apply 协议。
-- 由 脚本/freekill_probe/run_ltk.mjs 以 FK_2V2_SCRIPT 指向本文件执行。

local Room = require "ltk.server.room"

fk.Player_Invalid = 0
fk.Player_Online = 1
fk.Player_Trust = 2
fk.Player_Run = 3
fk.Player_Leave = 4
fk.Player_Robot = 5
fk.Player_Offline = 6

local captured = {}
local CAPTURE_MAX = 12
local function sanitize(v, depth)
  local t = type(v)
  if t == "nil" or t == "boolean" or t == "number" or t == "string" then return v end
  if t ~= "table" then return tostring(v) end
  if depth > 4 then return "<depth>" end
  local out = {}
  for k, x in pairs(v) do
    local kk = (type(k) == "string" or type(k) == "number") and k or tostring(k)
    local ok, val = pcall(sanitize, x, depth + 1)
    if ok then out[kk] = val end
  end
  return out
end

local function makeQList(arr)
  return setmetatable(arr, { __index = {
    length = function(self) return #self end,
    at = function(self, i) return self[i + 1] end,
  } })
end

local function makeFakePlayer(id)
  local p = { id = id, state = fk.Player_Trust, _thinking = false, _died = false }
  function p:getId() return self.id end
  function p:setId(v) self.id = v end
  function p:getScreenName() return "probe_req_" .. tostring(self.id) end
  function p:setScreenName(n) self.screenName = n end
  function p:getAvatar() return "guojia" end
  function p:getState() return self.state end
  function p:setState(s) self.state = s end
  function p:doRequest(command, data, timeout, timestamp)
    if #captured < CAPTURE_MAX then
      local ok, decoded = pcall(cbor.decode, data)
      local rec = { seq = #captured + 1, seat = self.id, command = command, decoded_ok = ok,
        raw_type = type(data), raw_len = type(data) == "string" and #data or -1 }
      if ok then rec.data = sanitize(decoded, 0) else rec.data_str = tostring(data):sub(1, 300) end
      captured[#captured + 1] = rec
    end
  end
  function p:waitForReply(timeout) return "__notready" end
  function p:doNotify(command, data) end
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

local settings = cbor.encode {
  gameMode = "m_2v2_mode", playerNum = 4,
  enableFreeAssign = false, enableDeputy = false, enableObserverViewCard = false,
  generalNum = 3, generalTimeout = 10, luckTime = 0, password = "",
  disabledPack = {}, disabledGenerals = {}, timeout = 15, disableSameConvert = false,
  bpObserverViewPick = false, enable2v2BP = false, enable2v2Duel = false, enableLimitFeiyang = false,
  bpGeneralNum = 24, bpBanNum = 2, bpReserveNum = 5, bpTimeout = 15,
  _game = { enableDeputy = false, generalTimeout = 10, luckTime = 0, timeoutAsGeneralTimeout = false },
  _mode = {},
}

local players = {}
for i = 1, 4 do players[i] = makeFakePlayer(i) end

local fakeRoom = { id = 1, owner = players[1], observers = makeQList {}, timeout = 15 }
local npcSeq = 0
function fakeRoom:addNpc()
  npcSeq = npcSeq + 1
  local npc = makeFakePlayer(-1 - npcSeq)
  return npc
end
function fakeRoom:removeNpc() end
function fakeRoom:getId() return self.id end
function fakeRoom:getPlayers() return makeQList(players) end
function fakeRoom:getOwner() return self.owner end
function fakeRoom:getObservers() return self.observers end
function fakeRoom:hasObserver() return false end
function fakeRoom:getTimeout() return self.timeout end
function fakeRoom:delay() end
function fakeRoom:updatePlayerWinRate() end
function fakeRoom:updateGeneralWinRate() end
function fakeRoom:gameOver() end
function fakeRoom:setRequestTimer() end
function fakeRoom:destroyRequestTimer() end
function fakeRoom:increaseRefCount() end
function fakeRoom:decreaseRefCount() end
function fakeRoom:getSessionId() return 0 end
function fakeRoom:getSessionData() return "{}" end
function fakeRoom:setSessionData() end
function fakeRoom:settings() return settings end

RoomInstance = Room:new(fakeRoom)
local room = RoomInstance
local ok, err = xpcall(function()
  room:resume()
  for i = 1, 240 do
    local finished = room:resume()
    if #captured >= CAPTURE_MAX or finished then break end
  end
end, function(e) return tostring(e) .. "\n" .. debug.traceback("", 2) end)
RoomInstance = nil

print("[probe] ok=" .. tostring(ok) .. (ok and "" or (" err=" .. tostring(err))))
local json_ok, encoded = pcall(json.encode, captured)
if json_ok then
  print("[probe] captured_json=" .. encoded)
else
  print("[probe] captured_json_encode_failed=" .. tostring(encoded))
end
return "OK"
