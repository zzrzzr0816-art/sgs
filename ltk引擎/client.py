"""ltk 2v2 离线规则裁判 Python 客户端（stdio JSON 协议）。

用法：
    from ltk引擎.client import LtkOracleClient
    with LtkOracleClient() as c:
        print(c.ping())
        m = c.new_match(seed=1)
        la = c.legal_actions(seat=1)
        c.apply(seat=1, action={"kind": "ai"})
        print(c.observe(seat=1))

服务端：`node ltk引擎/server/ltk_service.mjs`（内部用 wasmoon 加载 FreeKill 主仓 v0.5.25 树 + gamemode + utility）。
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # D:/sgs
DEFAULT_SERVICE = ROOT / "ltk引擎" / "server" / "ltk_service.mjs"
DEFAULT_NODE = os.environ.get("LTK_NODE", "node")
WASMOON_PKG = ROOT / "研究资料" / "工具" / "wasmoon" / "package.json"


class LtkError(RuntimeError):
    pass


class LtkOracleClient:
    def __init__(self, node: str = DEFAULT_NODE, service: Path = DEFAULT_SERVICE,
                 startup_timeout: float = 30.0, extra_env: dict | None = None):
        self.node = node
        self.service = Path(service)
        env = dict(os.environ)
        env.setdefault("FK_WASMOON", str(WASMOON_PKG))
        if extra_env:
            env.update(extra_env)
        self.proc = subprocess.Popen(
            # 以 node -e "import(<file URI>)" 启动：避免脚本中文路径进入 emscripten 的 `_` 环境变量
            # 触发 environ_get 断言（WASM Aborted）；URI 会做百分号编码，argv 保持 ASCII。
            [node, "-e", f"import({json.dumps(self.service.resolve().as_uri())}).catch(e=>{{console.error(e&&e.stack||e);process.exit(1)}})"],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=env,
        )
        self._seq = 0
        self._stderr_lines: list[str] = []
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()
        # 关键：stdout 由独立读线程消费 + 调用方带超时等待。
        # 服务端如果卡住不回包（lua/wasm 死循环等），call 不会永久阻塞。
        self._responses: queue.Queue = queue.Queue()
        self._reader_thread = threading.Thread(target=self._read_loop, daemon=True)
        self._reader_thread.start()
        self.call_timeout = float(os.environ.get("LTK_CALL_TIMEOUT", "20"))
        self._dead = False
        self.ready = None
        self.startup_ms = None
        self._wait_ready(startup_timeout)

    def _drain_stderr(self):
        for line in self.proc.stderr:
            self._stderr_lines.append(line.rstrip())
            if len(self._stderr_lines) > 400:
                del self._stderr_lines[:100]

    def _read_loop(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self._responses.put(msg)
        finally:
            self._responses.put(None)

    def _wait_ready(self, timeout: float):
        deadline = time.time() + timeout
        while time.time() < deadline:
            remain = max(0.1, deadline - time.time())
            try:
                msg = self._responses.get(timeout=remain)
            except queue.Empty:
                break
            if msg is None:
                raise LtkError("service exited before ready: " + self.stderr_tail())
            if msg.get("event") == "ready":
                self.ready = msg
                self.startup_ms = msg.get("startup_ms")
                return
        raise LtkError("service ready timeout: " + self.stderr_tail())

    def stderr_tail(self, n: int = 30) -> str:
        return "\n".join(self._stderr_lines[-n:])

    def call(self, method: str, **params) -> dict:
        if self._dead:
            raise LtkError("service marked dead after previous timeout")
        self._seq += 1
        req = {"id": self._seq, "method": method, "params": params}
        try:
            self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, ValueError) as exc:
            raise LtkError("service pipe closed: " + self.stderr_tail()) from exc
        try:
            resp = self._responses.get(timeout=self.call_timeout)
        except queue.Empty:
            self._dead = True
            raise LtkError(f"{method} timeout after {self.call_timeout:.1f}s "
                           f"(service stuck): " + self.stderr_tail())
        if resp is None:
            self._dead = True
            raise LtkError("service exited: " + self.stderr_tail())
        if not resp.get("ok", False):
            raise LtkError(f"{method} failed: {resp.get('error') or resp.get('result')}")
        return {"result": resp.get("result"), "meta": resp.get("meta", {})}

    # ---- 便捷封装（返回 result 本体）----
    def ping(self):
        return self.call("ping")["result"]

    def new_match(self, seed: int = 1, generals=None, opening_hands=None, extra_deck=None, deck=None):
        return self.call("new_match", seed=seed, generals=generals or [],
                         opening_hands=opening_hands or None, extra_deck=extra_deck or [],
                         deck=deck or None)["result"]

    def legal_actions(self, seat: int):
        return self.call("legal_actions", seat=seat)["result"]

    def apply(self, seat: int, action: dict, **params):
        return self.call("apply", seat=seat, action=action, **params)["result"]

    def import_full_state(self, state: dict):
        return self.call("import_full_state", state=state)["result"]

    def observe(self, seat: int | None = None, full: bool = False):
        return self.call("observe", seat=seat, full=full)["result"]

    def export_log(self):
        return self.call("export_log")["result"]

    def digest(self) -> str:
        import hashlib
        payload = self.call("digest")["result"]["payload"]
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def close(self):
        try:
            if self.proc.poll() is None:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
        finally:
            try:
                self.proc.stdout.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


if __name__ == "__main__":
    with LtkOracleClient() as c:
        print(json.dumps({"ready": c.ready, "ping": c.ping()}, ensure_ascii=False, indent=2))
