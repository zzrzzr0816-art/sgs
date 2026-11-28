-- 新月杀 ltk headless 探针：Lua 侧 shim + 自定义 require/dofile
-- 由 run_ltk.mjs 注入以下 host 函数后 doString 本文件：
--   __readHostFile(abs) -> string|nil
--   __existsHost(abs) -> boolean
--   __isDirHost(abs) -> boolean
--   __listDirHost(abs) -> "\n" 分隔的目录名
--   __listPackagesHost() -> "\n" 分隔的包目录名
--   __resolveModule(name) -> abs|nil
--   __nowMs() -> number
--   __FK_ROOT -> 绝对路径字符串（FreeKillCore 根）

local __read = __readHostFile
local __exists = __existsHost
local __isdir = __isDirHost
local __listdir = __listDirHost
local __listpkgs = __listPackagesHost
local __resolve = __resolveModule
local __now = __nowMs
local __root = __FK_ROOT

__cwd = __root

local function splitlines(s)
  local t = {}
  if s == nil or s == "" then return t end
  for line in (s .. "\n"):gmatch("(.-)\n") do
    if line ~= "" then t[#t + 1] = line end
  end
  return t
end

local function normalize(p)
  if p == nil or p == "" then return __cwd end
  p = tostring(p)
  if p:match("^%a:/") then return p end
  local parts = {}
  local s = __cwd .. "/" .. p
  for seg in s:gmatch("[^/]+") do
    if seg == ".." then
      table.remove(parts)
    elseif seg ~= "." and seg ~= "" then
      parts[#parts + 1] = seg
    end
  end
  return table.concat(parts, "/")
end

-- 逻辑路径 -> 宿主路径：packages/<pkg>/... 由驱动按“core 内容包 + 扩展包”映射到实际目录。
-- packages 根返回哨兵串；驱动侧 __mapHostPath 负责全部映射。
local __maphost = __mapHostPath
local PACKAGES_SENTINEL = "!#packages"
local function fs_path(p)
  return __maphost(normalize(p))
end

-- ============ C++/Qt 绑定面 shim（fk.*） ============
fk = {
  qInfo = function(fmt, ...)
    if select("#", ...) > 0 then
      local ok, s = pcall(string.format, fmt, ...)
      fmt = ok and s or tostring(fmt) .. " " .. table.concat({ ... }, " ")
    end
    print("[qInfo] " .. tostring(fmt))
  end,
  qWarning = function(fmt, ...)
    if select("#", ...) > 0 then
      local ok, s = pcall(string.format, fmt, ...)
      fmt = ok and s or tostring(fmt) .. " " .. table.concat({ ... }, " ")
    end
    print("[qWarning] " .. tostring(fmt))
  end,
  qCritical = function(fmt, ...)
    if select("#", ...) > 0 then
      local ok, s = pcall(string.format, fmt, ...)
      fmt = ok and s or tostring(fmt) .. " " .. table.concat({ ... }, " ")
    end
    print("[qCritical] " .. tostring(fmt))
  end,
  qDebug = function(fmt, ...)
    if select("#", ...) > 0 then
      local ok, s = pcall(string.format, fmt, ...)
      fmt = ok and s or tostring(fmt)
    end
    print("[qDebug] " .. tostring(fmt))
  end,
  GetMicroSecond = function() return math.floor(__now() * 1000) end,
  GetDisabledPacks = function() return "[]" end,
}

-- FileIO 实际由 lua/core/util.lua 组装（它引用 fk.QmlBackend_*）
fk.QmlBackend_pwd = function() return __cwd end
fk.QmlBackend_ls = function(p)
  local abs = fs_path(p)
  if abs == PACKAGES_SENTINEL then return splitlines(__listpkgs()) end
  return splitlines(__listdir(abs))
end
fk.QmlBackend_cd = function(p)
  __cwd = fs_path(p)
  return true
end
fk.QmlBackend_exists = function(p)
  local abs = fs_path(p)
  if abs == PACKAGES_SENTINEL then return true end
  return __exists(abs)
end
fk.QmlBackend_isDir = function(p)
  local abs = fs_path(p)
  if abs == PACKAGES_SENTINEL then return true end
  return __isdir(abs)
end

-- ============ 模块加载器（wasmoon 无宿主文件系统，require/dofile 全部走 host 回调） ============
__loaded = {}

local function loadhost(abs, chunkname)
  local src = __read(abs)
  if src == nil then return nil, "cannot read host file: " .. tostring(abs) end
  -- C++ 侧用 luaL_loadfile，它会跳过 UTF-8 BOM；load(string) 不会，这里补上
  if src:sub(1, 3) == "\239\187\191" then src = src:sub(4) end
  local f, err = load(src, "@" .. (chunkname or abs))
  return f, err
end

function dofile(path)
  local abs = fs_path(path)
  print("[dofile] " .. tostring(path))
  local f, err = loadhost(abs, tostring(path))
  if not f then error(err, 2) end
  return f()
end

function require(name)
  if __loaded[name] ~= nil then return __loaded[name] end
  local abs = __resolve(name)
  if abs == nil then
    error("probe-loader: module '" .. tostring(name) .. "' not found", 2)
  end
  print("[require] " .. name)
  local f, err = loadhost(abs, tostring(name))
  if not f then error(err, 2) end
  local ret = f(name, abs)
  if ret == nil then ret = true end
  __loaded[name] = ret
  return ret
end

-- 供驱动读取状态
__probe = {
  errors = {},
  loaded = __loaded,
}

function __probe_run(fn)
  local ok, err = xpcall(fn, function(e)
    return tostring(e) .. "\n" .. debug.traceback("", 2)
  end)
  return ok, err
end
