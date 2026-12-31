# 实机帧率复测 · Runbook

> 目的：用最少的操作、最短的时间，回答三个问题：
> ① 帧率缓存有没有生效？② 真实 fps 是多少？③ 两个默认关闭的开关值不值得打开？
> 每次复测约 3 分钟。**不需要开新窗口**，只操作已打开的三国杀。

## 0. 前置检查（10 秒）

```powershell
# 窗口必须在、且不是最小化（最小化时抓屏层会直接拒绝）
python -X utf8 -c "import sys;sys.path.insert(0,'.');from sgs_core.app.live_capture import list_windows;[print(w) for w in list_windows('三国杀') if w.process!='DeepSeek Harness.exe']"

# 确认没有残留进程
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Measure-Object | Select-Object Count
```

期望：`minimized=False`、`client_size=(431, …)`；进程数 0。

## 1. 复测配置（每次只改一行）

| 轮次 | 命令里的环境变量 | 回答什么问题 |
|---|---|---|
| A 基线 | `$env:SGS_ALGORITHM='1'` | 缓存生效后的真实 fps |
| B 公开牌缓存 | `$env:SGS_PUBLIC_CARDS_CACHE='1'` | UNKNOWN 状态角点扫描是否该复用 |
| C 慢读预算 | `$env:SGS_SLOW_READ_BUDGET='1'` | 1–2s 长帧是否被摊平 |
| D 两项都开 | 两个都设 `'1'` | 组合效果上限 |

> 每轮之间必须**完全停掉**再启动（见 §3），环境变量只对子进程生效。

## 2. 启动（后台、不抢前台）

```powershell
$env:SGS_ALGORITHM='1'
# 需要时再加：$env:SGS_PUBLIC_CARDS_CACHE='1' / $env:SGS_SLOW_READ_BUDGET='1'
$p = Start-Process "C:\Python314\python.exe" `
  -ArgumentList "-X","utf8","-m","sgs_core.app.supervisor","--max-hours","2" `
  -WorkingDirectory "D:\sgs" -WindowStyle Hidden -PassThru
```

等 60–90 秒（够跨过 2–3 个慢速读屏周期），期间**不要动鼠标/窗口**。

## 3. 停止

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'sgs_core\.app|spawn_main' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

停止后 `python.exe` 计数必须回到 0，否则下一轮会拿到脏数据。

## 4. 读什么

```powershell
# 最新会话目录
$s = Get-ChildItem 对局记录 -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1

# 帧率与每帧耗时
python -X utf8 -c "import json;d=json.load(open(r'$($s.FullName)\latest-runner.json',encoding='utf-8'));print('fps',d.get('fps'));print('loop',d.get('loop_timing'))"

# 最近 5 帧的分阶段耗时
python -X utf8 -c "import json;rows=[json.loads(l) for l in open(r'$($s.FullName)\observations.jsonl',encoding='utf-8') if l.strip()];[print(r.get('analysis_timing')) for r in rows[-5:]]"
```

**判读标准**

| 指标 | 通过线 |
|---|---|
| `latest-runner.json` 的 `fps` | ≥ 10（目标 12–15） |
| `analysis_timing.world_prep` 中位 | < 300ms（改前实机 1227–1904ms） |
| 单帧中位 `analysis_ms` | < 120ms |
| 点击/决策来源 | `plan_source` 不应退化成大量 `WAIT` |

## 5. 一轮完整的离线验证（不启动游戏）

```powershell
python -X utf8 临时文件\_verify_all.py
```

跑完会打印一段 ``` 包裹的摘要，直接贴回来即可。

## 6. 备注

- 复测只在**已经进入牌局**时才有意义；停在大厅/选将时 `stage` 不同，帧率不可比。
- 任何一轮出现 `error`、点击异常或 `DESYNC` 暴增，立即停止并保留该会话目录（不要删）。
