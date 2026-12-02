# -*- coding: utf-8 -*-
"""存档：plugin_data/astrbot_plugin_fatfish_promise/promise.json，重启不丢。

    {"schema": 1, "table": {承诺表}, "holds": {约束}, "events": [最近发生的事], "stats": {熔断、每天跳过了几次…},
     "ledger": {花费账本（fishkit 的 CostLedger 自己管这一节）}}

写（鱼力max 统一做法一.5）：
  - writer(路径, 数据) → 写成没有：main.py 注入 fishkit 的 atomic_write_json（临时文件 + fsync + os.replace；
    每天第一次写之前把旧文件复制进 backups/promise.bak-年月日.json，留 3 份）。不给 = 老写法（先写 .tmp 再换过去）。
  - 合并写：最快 3 秒写一次，剩下的后台那一圈补；后台那一圈用 save_async（序列化在事件循环里先做完，写盘放进线程）；
    terminate 里的 save(force=True) 照旧同步写。两路碰上也不会拿旧的盖新的（写盘那一下有锁、按版本号比）。
读（开机）：
  - 坏了（不是 JSON，或者是 JSON 但不是对象）→ 打警告、改名 promise.broken-<秒>.json 留着（最多留 5 份）；
    backups/ 里有好备份 → 用最新那份（马上写回主文件），没有才从空表开始；
  - 主文件不在、却有改了名的坏档（上次用备份恢复后还没写回就停了）→ 接着用备份，不当成新装；
  - 读不了（被杀毒 / 同步盘独占着，重试一会儿还不行）→ 这次运行只读：不写盘（不拿空表把好存档盖掉），打警告；
  - loaded_from / problem / saved_at 给体检看。
"""

import asyncio
import json
import threading
import time
from pathlib import Path

SCHEMA = 1
MIN_GAP = 3.0  # 合并写：两次写盘至少隔几秒（force 不管）
READ_TRIES = 20  # 读不了（被占着）重试几次，每次等 0.15 秒（约 3 秒）
KEEP_BROKEN = 5  # 改了名的坏档最多留几份（里面也有用户的数据，不能无限攒）
WARN_GAP = 300.0  # 写盘失败的警告最多几秒一行


class Store:
    def __init__(self, path, warn=None, clock=time.time, writer=None, backups=None):
        self.path = Path(path)
        self.warn = warn or (lambda m: None)
        self.clock = clock
        self.writer = writer
        self.backup_dir = Path(backups) if backups else self.path.parent / "backups"
        self.loaded_from, self.problem, self.readonly = "ok", "", False
        self.saved_at = 0.0  # 上次写成的时刻（体检看）
        self._saved_at = 0.0  # 上次试着写的时刻（合并写用）
        self._ver, self._written, self._dirty = 0, -1, False
        self._warned = -1e18
        self._wlock = threading.Lock()
        self.data = self._read()
        self.data.setdefault("schema", SCHEMA)
        for k in ("table", "holds", "stats"):
            if not isinstance(self.data.get(k), dict):
                self.data[k] = {}
        if not isinstance(self.data.get("events"), list):
            self.data["events"] = []
        self._dirty = False
        if self.loaded_from.startswith("backup:"):
            self.mark()
            self.save(force=True)  # 用了备份：马上写回主文件（写不成就留着脏，后台那一圈再写）

    # ───────── 脏了没有 ─────────
    @property
    def dirty(self):
        return self._dirty

    @dirty.setter
    def dirty(self, v):
        if v:
            self._ver += 1  # 每改一次记一个版本：写盘那一下据此判断「写的是不是最新的」
        self._dirty = bool(v)

    def mark(self):
        """有改动（记账、记一条事件、表改了……）：下次 save 写盘"""
        self.dirty = True

    # ───────── 读 ─────────
    def _read_text(self):
        return self.path.read_text(encoding="utf-8-sig")

    def _broken_files(self):
        try:
            fs = [f for f in self.path.parent.glob(f"{self.path.stem}.broken*{self.path.suffix}") if f.is_file()]
        except OSError:
            return []
        return sorted(fs, key=_mtime, reverse=True)

    def _backups(self):
        """backups/ 里这份存档的每日备份（fishkit 的名字：promise.bak-年月日[-tag].json），新的在前"""
        stem, suf = self.path.stem, self.path.suffix
        try:
            fs = [f for f in self.backup_dir.glob(f"{stem}.bak-*{suf}") if f.is_file()]
        except OSError:
            return []
        return sorted(fs, key=lambda f: (f.name[len(stem) + 5: len(f.name) - len(suf)].split("-", 1)[0], _mtime(f)), reverse=True)

    def _from_backups(self):
        for f in self._backups():
            try:
                d = json.loads(f.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if isinstance(d, dict):
                self.loaded_from = "backup:" + f.name
                return d
        return None

    def backup_day(self):
        """用了哪天的备份（「11-26」）；没用备份 → ''（文件名里的日期是 8 位数，别原样打进日志）"""
        if not self.loaded_from.startswith("backup:"):
            return ""
        day = self.loaded_from[len("backup:") + len(self.path.stem) + 5:].split("-", 1)[0].split(".", 1)[0]
        return f"{day[4:6]}-{day[6:8]}" if len(day) == 8 and day.isdigit() else "?"

    def _quarantine(self):
        """坏档改名 promise.broken-<秒>.json 留着（别拿空表覆盖掉：里面可能还有没做的事）；只留最近 KEEP_BROKEN 份"""
        try:
            self.path.replace(self.path.with_suffix(f".broken-{int(time.time())}.json"))
        except OSError:
            pass
        for old in [f for f in self._broken_files() if f.name.startswith(f"{self.path.stem}.broken-")][KEEP_BROKEN:]:
            try:
                old.unlink()
            except OSError:
                pass

    def _read(self):
        if not self.path.exists():
            if self._broken_files():  # 上次读坏了、用备份恢复以后还没写回主文件就停了：接着用备份，不当成新装
                got = self._from_backups()
                if got is not None:
                    self.problem = f"存档不在、上次坏的那份还留着：用 {self.backup_day()} 的备份接着用"
                    self.warn(self.problem)
                    return got
            self.loaded_from = "missing"
            return {}
        text, bad = None, ""
        for i in range(READ_TRIES):
            try:
                text = self._read_text()
                break
            except FileNotFoundError:
                self.loaded_from = "missing"
                return {}
            except ValueError as e:  # UnicodeDecodeError：内容坏了
                bad = repr(e)
                break
            except OSError as e:  # 被别的程序独占着：等一会儿再读
                if i >= READ_TRIES - 1:
                    self.readonly, self.loaded_from = True, "unreadable"
                    self.problem = "存档读不了（多半被杀毒 / 同步盘 / 备份软件占着）：这次运行不写盘（不拿空表盖掉它），占用解除后重载插件（插件卡片底部的刷新图标）"
                    self.warn(f"{self.problem}：{e!r}")
                    return {}
                time.sleep(0.15)
        if text is not None:
            try:
                d = json.loads(text)
            except ValueError as e:
                bad = repr(e)
            else:
                if isinstance(d, dict):
                    self.loaded_from = "ok"
                    return d
                bad = f"是 JSON，但不是对象（是 {type(d).__name__}）"
        self._quarantine()
        got = self._from_backups()
        if got is not None:
            self.problem = f"存档坏了（{bad[:120]}）：改名 promise.broken-<时间>.json 留着，用 {self.backup_day()} 的备份恢复了"
        else:
            self.loaded_from = "broken"
            self.problem = f"存档读不了（{bad[:120]}），改名留着、从空表开始（备份里也没有好的）"
        self.warn(self.problem)
        return got if got is not None else {}

    # ───────── 记一条「最近发生的」─────────
    def event(self, kind, text, now=None, cat="", uk="", ck="", **extra):
        """「最近发生的」记一条（留最近 100 条）。cat：原因的种类（没记上的那几种：quota / trip / off / unparsable …）；
        uk / ck：打码的人键 / 对话键（masker.key，纯字母、没有原号）；extra：额外的字段（main.py 记 masked=True）"""
        e = {"t": int(now if now is not None else self.clock()), "kind": kind, "text": str(text)[:200]}
        for k, v in (("cat", cat), ("uk", uk), ("ck", ck)):
            if v:
                e[k] = str(v)[:40]
        e.update(extra)
        self.data["events"] = self.data["events"][-99:] + [e]
        self.mark()

    # ───────── 写 ─────────
    def _warn_once(self, m):
        now = time.time()
        if now - self._warned >= WARN_GAP:
            self._warned = now
            self.warn(m)

    def _do_write(self, data):
        if self.writer is not None:
            return bool(self.writer(self.path, data))
        self.path.parent.mkdir(parents=True, exist_ok=True)  # 老写法：先写 .tmp 再换过去
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)
        return True

    def _write(self, data, ver, block=True):
        """真的写盘（在线程里也能调）→ True / False（没成）/ None（另一路正在写、这次不等）。
        比我新的已经写下去了（ver 更小）→ 不写，当写成了"""
        if not self._wlock.acquire(blocking=block):
            return None
        try:
            if ver <= self._written:
                return True
            ok = self._do_write(data)
            if ok:
                self._written = ver
            return ok
        finally:
            self._wlock.release()

    def _due(self, force):
        if self.readonly or not (self._dirty or force):
            return False
        now = time.time()
        if not force and now - self._saved_at < MIN_GAP:
            return False
        self._saved_at = now
        return True

    def _done(self, ok, ver):
        if ok:
            self.saved_at = time.time()
            if self._ver == ver:  # 写的这几毫秒里又改了（save_async）：还算脏
                self._dirty = False
            return True
        if ok is False:
            self._warn_once("存档没写成（过一会儿再写）")
        self._dirty = True
        return False

    def save(self, force=False):
        """有改动就存（AstrBot 被直接关掉时不会调 terminate）：最快 3 秒一次，剩下的后台那一圈补；force 马上写。
        → 写成了没有。只读（开机时存档读不了）→ 不写"""
        if not self._due(force):
            return False
        ver = self._ver
        try:
            ok = self._write(self.data, ver, block=force)  # 事件循环里直接写：不用拷贝（没有别的线程碰 self.data）
        except Exception as e:
            self._warn_once(f"存档失败：{e!r}")
            ok = False
        return self._done(ok, ver)

    async def save_async(self, force=False):
        """同 save，但写盘（fsync、os.replace、每日备份，Windows 上可能卡几十毫秒）放进线程；
        数据先在事件循环里拷一份（序列化一遍），别的协程同时改 self.data 也不会写出半截"""
        if not self._due(force):
            return False
        ver = self._ver
        try:
            snap = json.loads(json.dumps(self.data, ensure_ascii=False, default=str))
        except Exception as e:
            self._warn_once(f"存档序列化失败（这次没写）：{e!r}")
            self._dirty = True
            return False
        try:
            ok = await asyncio.to_thread(self._write, snap, ver, True)
        except Exception as e:
            self._warn_once(f"存档失败：{e!r}")
            ok = False
        return self._done(ok, ver)

    def health(self):
        """给体检 / 面板：怎么读进来的（ok / missing / backup / broken / unreadable）、哪天的备份、出过什么问题、上次写成是几点"""
        lf = self.loaded_from
        return {
            "loaded_from": "backup" if lf.startswith("backup:") else lf,
            "backup_day": self.backup_day(),
            "problem": self.problem,
            "readonly": self.readonly,
            "saved_at": int(self.saved_at),
        }


def _mtime(f):
    try:
        return f.stat().st_mtime
    except OSError:
        return 0.0
