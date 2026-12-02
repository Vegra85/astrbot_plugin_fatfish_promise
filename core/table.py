# -*- coding: utf-8 -*-
"""承诺表（不依赖 AstrBot）：机器人答应过谁、在哪、什么时候做什么。

两种都记在这张表里，编号共用：
  task    到点要做的事（说清楚了时间：「明早 8 点提醒你」「每晚十点半叫你去睡」）—— 到点插件替它去做
  promise 没说时间的答应（「等会帮你查」「回头告诉你」）—— 不会到点去做，只在他下次来找它时让它知道还欠着

为什么要表：机器人说的话是模型写的字，做的事是代码执行的动作，两边原来没绑在一起。
说了就进表 → 到点去做 → 做成 / 没做成都写回来 → 下次说话时它看得到。

（promise-02；v0.3.0）跟 AstrBot 自带的定时任务（future_task 工具）撞车：模型这一轮用它定成了提醒，这一轮整个交给它（main.py / runner 管，
这张表不用比时间）。
（promise-06）没说时间的答应，机器人自己说做完了 → done(by="said")，面板写「做了（它自己说做完了）」。
（promise-12，面板的写操作）重复的事能暂停 / 恢复：状态 paused（「暂停了」）—— 不到点、不算「还没做的」（pending 不含它），
但跟还没做的一样不被清理、能取消；恢复时排好的那次已经过了 → 排到下一次。推迟（snooze）只挪这一次：
重复的推迟以后，下一次还按原来的钟点排（base_due 记着原来那次）。
（v0.3.0，统一做法十一.4「这一阵」）暂停能带个点（pause_until）：到点自己恢复（wake_paused，后台那一圈调；中间过掉的几次不补，
  跟手动恢复一样）；不带 = 一直暂停（手动恢复）。推迟记着推迟前的那个点（snooze_from）：面板提示条里的「撤销」= 改回去（unsnooze）。
（11-27 promise-04）每隔多久（repeat = interval，every = 隔几分钟）：下一次 = 上一次 + k × 间隔（关机几天也一步算出来）；
  落在夜里（night_from ~ wake_hour，main.py 从 hold 组传过来）的那几次顺延到起床（wake_hour 点整，从那儿接着隔），
  interval_night_skip 关了就不顺延；每件每天最多发 INTERVAL_DAY_MAX（16）次，够了排到第二天；最短间隔 min_interval_min
  （不低于 15），群里记的一律至少 60 分钟（不够的不记）。
  一共几次（left）：每次做了 / 没做成都减一，减到 0 这串就做完了；到哪天为止（until）：下一次到了截止就做完了。
（promise-23⑦）欠着的道歉 APOLOGY_DAYS（30）天还没机会说（他一直没来找它）→ 转「过期」（apology = expired），不再进给模型的状态；
  转过期的那一刻记在 apo_end，清理按它往后再留 keep_days 天（面板还看得到）。
（promise-10）被提醒的人不在这个群了（main 那边明确查到的）：重复的停掉（stop：暂停，写着原因，面板看得到、能恢复；
  停了 keep_days 天还没恢复就当取消、之后照常清理），一次性的记成没做成（runner 那边做）。
"""

import re

from . import privacy as pv
from .clock import day, fmt, span, when_text
from .failure import retry_after
from .when import (
    GROUP_MIN_EVERY,
    INTERVAL_DAY_MAX,
    MIN_EVERY,
    every_text,
    first_weekday,
    in_night,
    left_text,
    next_after,
    next_day_start,
    next_interval,
    night_end,
    repeat_full,
    repeat_text,
)

DEFAULTS = {
    "max_pending": 5,  # 每人同时最多挂几件到点的事（按「谁让定的」算）
    "max_daily": 10,  # 每人每天最多新加几件
    "admin_unlimited": True,  # 管理员不限
    "grace_min": 60,  # 到点没做成：这么多分钟内补上；再晚记成没做成
    "keep_days": 30,  # 做完 / 取消 / 没做成的留几天（面板看得到）
    "done_note_hours": 2,  # 做完以后多久内，跟他说话时告诉模型这件刚做过
    "dedupe_sec": 600,  # 同一个人、同一个对话、时间差不到这么多秒 → 算同一件（「提醒他起床」「叫他起床」不会 @ 他两次）
    "promise_days": 3,  # 没说时间的答应：最多挂几天
    "promise_shows": 3,  # 最多提几次
    "promise_after_min": 30,  # 答应完多久才提（刚答应完接着聊的那几句里不提）
    "promise_gap_min": 90,  # 提过一次隔多久再提
    "promise_max": 5,  # 同一个人在同一个对话里最多挂几件（多了丢最早的）
    # （11-27 promise-04）每隔多久的事
    "min_interval_min": 30,  # 最短间隔（分钟；不低于 15，群里一律至少 60）
    "interval_night_skip": True,  # 落在夜里的那几次顺延到起床
    "night_from": 23,  # 夜里从几点算起（main.py 从 hold 组传过来，跟「夜里说要睡」一个口径）
    "wake_hour": 8,  # 起床是几点
}
STATUS_TEXT = {"pending": "等着", "done": "做了", "missed": "没做成", "cancelled": "取消了", "expired": "过期了", "paused": "暂停了"}
APOLOGY_TEXT = {"owed": "欠着道歉", "told": "已经跟他说过", "expired": "道歉过期了（一直没等到他来）"}
APOLOGY_DAYS = 30  # （promise-23⑦）欠着的道歉留几天（他一直不来找它，就不再提）
STOP_BY = "插件"  # （promise-10）插件自己停掉的（被提醒的人不在群了）：暂停人写这个
LIVE = ("pending", "paused")  # 还挂着的（不清理、能取消）；到点去做的只有 pending
SNOOZE_MAX = 1440  # 推迟最多几分钟（一天）
SAID_DONE_TEXT = "做了（它自己说做完了）"  # 没说时间的答应，机器人在话里交了结果（done by="said"）
OFFLINE_WHY = "到点那会儿机器人没开着（关机 / 重启 / 掉线）"


def is_group(conv):
    return ":GroupMessage:" in str(conv or "")


def seen_in(task_conv, here):
    """记在 task_conv 的事，在 here 这个对话里给不给看：
    同一个对话给；群里记的、在他私聊里也给（群里本来大家都看得到）；私聊里记的不进群、A 群的不进 B 群（隐私）"""
    a, b = str(task_conv or ""), str(here or "")
    return a == b or (bool(b) and not is_group(b) and is_group(a))


def _norm(s):
    return re.sub(r"[\s\W_]+", "", str(s or "")).lower()


def same_thing(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a))


def ref_num(x):
    """「#3」「3」「编号3」→ 3；不是 → None"""
    m = re.search(r"\d+", str(x if x is not None else ""))
    return int(m.group(0)) if m else None


def _num(x):
    """数字（时间戳这类）；看不懂 → 0"""
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


class Table:
    def __init__(self, data, tz=None, conf=None, log=None, mask=None):
        """mask：打码器（main.py 注入 fishkit 的 Masker）—— 只管这张表自己打的日志（谁、在哪、原话）；
        存档里照旧存原号。不给 = 老样子原样写（老单测）"""
        self.mask = mask
        self.d = data if isinstance(data, dict) else {}
        self.d.setdefault("seq", 0)
        self.d.setdefault("tasks", [])
        self.d.setdefault("notes", [])
        if not isinstance(self.d["tasks"], list):
            self.d["tasks"] = []
        if not isinstance(self.d["notes"], list):
            self.d["notes"] = []
        self.tz = tz
        self.c = dict(DEFAULTS)
        self.configure(conf)
        self.log = log or (lambda m: None)
        self.dirty = False

    def configure(self, conf=None):
        for k, v in (conf or {}).items():
            if k in DEFAULTS and v is not None:
                self.c[k] = type(DEFAULTS[k])(v)

    @property
    def tasks(self):
        return self.d["tasks"]

    def _touch(self):
        self.dirty = True

    def _who(self, name, uid):
        """日志里的人：打码 → 名字只留第一个字（没名字写编号）；不打码 → 老样子"""
        return pv.who(name, uid, self.mask)

    def _what(self, t, n, what=None):
        """日志里的「做什么」：打码时把这个人的名字也换成首字、长数字换掉"""
        return pv.hide(t.get("what") if what is None else what, n, self.mask, pv.names_of(t.get("who_name")))

    # ───────── 查 ─────────
    def find(self, ref):
        n = ref_num(ref)
        if n is None:
            return None
        return next((t for t in self.tasks if t.get("n") == n), None)

    def pending(self, kind="task", who=None, conv=None, by=None):
        out = []
        for t in self.tasks:
            if t.get("status") != "pending" or (kind and t.get("kind", "task") != kind):
                continue
            if who is not None and str(t.get("who")) != str(who):
                continue
            if conv is not None and t.get("conv") != conv:
                continue
            if by is not None and str(t.get("by") or t.get("who")) != str(by):
                continue
            out.append(t)
        return out

    def paused(self, conv=None):
        """暂停着的（重复的事，面板里停的）：不到点去做，也不在 pending 里"""
        return [t for t in self.tasks if t.get("status") == "paused" and (conv is None or t.get("conv") == conv)]

    def mine(self, uid, conv, admin=False):
        """这个人在这个对话里能改 / 能取消的（本人的；管理员 = 这个对话里所有的）→ 抽取时给模型看编号"""
        uid = str(uid)
        out = [
            t
            for t in self.pending(kind=None, conv=conv)
            if admin or uid in (str(t.get("who")), str(t.get("by") or t.get("who")))
        ]
        return sorted(out, key=lambda t: (t.get("kind") != "task", float(t.get("due") or 0), t.get("n", 0)))

    @staticmethod
    def can_edit(t, uid, admin=False):
        return bool(admin) or str(uid) in (str(t.get("who")), str(t.get("by") or t.get("who")))

    # ───────── 记 ─────────
    def add_task(
        self,
        conv,
        umo,
        scene,
        who,
        who_name,
        what,
        due,
        repeat=None,
        via="at",
        by=None,
        say="",
        ask="",
        now=0.0,
        admin=False,
        src="chat",
        dom=None,
        every=None,
        left=None,
        until=None,
    ):
        """记一件到点要做的事 → (那件事, "") / (同一件已经记过的, "dup") / (None, 为什么没记上)。
        （promise-04）every：每隔多久的（repeat = interval）隔几分钟；left：一共几次（含第一次）；until：到这一刻为止（不含）"""
        who, req = str(who or ""), str(by or who or "")
        what = str(what or "").strip()[:120]
        if not who:
            return None, "不知道是给谁的"
        if not what:
            return None, "不知道到点要做什么"
        if not due:
            return None, "时间没看懂"
        due = float(due)
        if due < now - 60:
            return None, "那个时间已经过了"
        if repeat == "interval":
            try:
                every = int(round(float(every or 0)))
            except (TypeError, ValueError):
                every = 0
            if every <= 0:
                return None, "每隔多久没看懂"
            grp = scene == "group" or is_group(conv)
            floor = self.every_floor(grp)
            if every < floor:
                return None, f"间隔太短（{every_text(every)}；{'群里' if grp else ''}最少每 {floor} 分钟）"
            due = self._awake_slot(due)  # 第一次就落在夜里：顺延到起床
        else:
            every = None
        try:
            left = int(left) if left not in (None, "", 0) and repeat else None
        except (TypeError, ValueError):
            left = None
        if left is not None and not 1 <= left <= 1000:
            left = None  # 乱给的次数（负的、太大的）不认：照旧不限次数
        try:
            until = float(until) if until and repeat else None
        except (TypeError, ValueError):
            until = None
        if repeat == "weekdays":
            due = first_weekday(due, self.tz)
        if until and due >= until:
            return None, "截止的那天已经过了（第一次就在截止以后）"
        for t in self.pending("task", who=who, conv=conv):
            # 同一个人、同一个对话、时间差 10 分钟以内（重不重复也一样）→ 就是同一件：机器人换个说法复述一遍
            # （「记着呢 明早 8 点叫你」）、同一件事说成「提醒他起床」「叫他起床」，都不新增，只更新说法。
            # 先认这个、再看名额 —— 不然第 5 件说第二遍会被当成「满了」。每隔多久的：间隔也得一样
            if (abs(float(t.get("due") or 0) - due) < self.c["dedupe_sec"] and (t.get("repeat") or None) == (repeat or None)
                    and (repeat != "interval" or int(t.get("every") or 0) == every)):
                if say:
                    t["say"] = str(say)[:80]
                if ask:
                    t["ask"] = str(ask)[-120:]
                if not same_thing(t.get("what"), what) and len(_norm(what)) > len(_norm(t.get("what"))):
                    t["what"] = what  # 新说法更具体就换上
                if left and t.get("left") is None:
                    t["left"] = left  # 复述时补上了「一共几次 / 连续几天」：只会让它少发，照记
                if until and not t.get("until"):
                    t["until"] = until
                self._touch()
                return t, "dup"
        if not (admin and self.c["admin_unlimited"]) and src != "panel":
            pend = self.pending("task", by=req)
            if len(pend) >= self.c["max_pending"]:
                return None, f"他已经挂着 {len(pend)} 件到点的事（每人最多 {self.c['max_pending']} 件）"
            today = day(now, self.tz)
            made = [
                t
                for t in self.tasks
                if t.get("kind", "task") == "task"
                and str(t.get("by") or t.get("who")) == req
                and t.get("src") != "panel"
                and day(float(t.get("created") or 0), self.tz) == today
            ]
            if len(made) >= self.c["max_daily"]:
                return None, f"今天已经答应他 {len(made)} 件了（每人每天最多 {self.c['max_daily']} 件）"
        t = self._new("task", conv, umo, scene, who, who_name, what, say, ask, req, now, src)
        t.update({"due": due, "repeat": repeat or None, "via": via if via in ("at", "private") else "at"})
        if repeat in ("monthly", "yearly"):
            t["dom"] = int(dom or 0) or int(fmt(due, self.tz, "%d"))
        if every:
            t["every"] = every
        if left:
            t["left"] = left
        if until:
            t["until"] = until
        self.tasks.append(t)
        self._touch()
        rf = repeat_full(t, self.tz)
        self.log(
            f"记下 #{t['n']}：{when_text(due, now, self.tz)} {self._what(t, 40)}"
            + (f"（{rf}）" if rf else "")
            + f" → {'私聊发给' if t['via'] == 'private' else '在这里 @'}「{self._who(who_name, who)}」"
        )
        return t, ""

    # ───────── （promise-04）每隔多久：最短间隔、夜里顺延、一天最多几次 ─────────
    def every_floor(self, group=False):
        """最短间隔（分钟）：配置的 min_interval_min（不低于 15）；群里一律至少 60"""
        try:
            floor = max(MIN_EVERY, int(self.c.get("min_interval_min") or 30))
        except (TypeError, ValueError):
            floor = 30
        return max(GROUP_MIN_EVERY, floor) if group else floor

    def _night(self):
        """夜里顺延开着 → (night_from, wake_hour)；关着 → None"""
        if not self.c.get("interval_night_skip", True):
            return None
        try:
            return int(self.c.get("night_from", 23)), int(self.c.get("wake_hour", 8))
        except (TypeError, ValueError):
            return 23, 8

    def _awake_slot(self, ts):
        """落在夜里 → 顺延到起床（wake_hour 点整）；不在夜里 / 顺延关着 → 原样"""
        nw = self._night()
        if nw and in_night(ts, self.tz, *nw):
            return night_end(ts, self.tz, nw[1])
        return float(ts)

    def _day_used(self, t, ts):
        """这件事在 ts 那一天已经了结了几次（做了 / 没做成都算；hist 留最近 20 次，一天最多 16 次够数）"""
        d = day(ts, self.tz)
        n = 0
        for h in t.get("hist") or []:
            try:
                if h.get("due") and day(float(h["due"]), self.tz) == d:
                    n += 1
            except (TypeError, ValueError):
                continue
        return n

    def _interval_after(self, t, base, now):
        """每隔多久的：base 往后、晚于 now 的下一次 —— 落在夜里顺延到起床，那一天已经够 INTERVAL_DAY_MAX 次 → 第二天的第一次"""
        every = t.get("every")
        n = next_interval(base, every, now)
        for _ in range(8):
            n = self._awake_slot(n)
            if self._day_used(t, n) < INTERVAL_DAY_MAX:
                return n
            n = next_interval(n, every, next_day_start(n, self.tz) - 1)
        return n

    def _after(self, t, base, now):
        """重复的：从 base 那次往后、晚于 now 的下一次；过了截止（until）/ 算不出来 → None"""
        if t.get("repeat") == "interval":
            n = self._interval_after(t, base, now) if t.get("every") else None
        else:
            n = next_after(base, t.get("repeat"), now, self.tz, t.get("dom"))
        try:
            u = float(t.get("until") or 0)
        except (TypeError, ValueError):
            u = 0.0
        if n is None or (u and n >= u):
            return None
        return n

    def _next(self, t, now):
        """重复的这一次了结了（做了 / 没做成）→ 下一次的时间；一共几次用完了（left 减到 0）/ 过了截止 → None（这串做完了）"""
        base = self._series_due(t)
        if t.get("left") is not None:
            try:
                t["left"] = int(t["left"]) - 1
            except (TypeError, ValueError):
                t.pop("left", None)
            if t.get("left") is not None and t["left"] <= 0:
                return None
        return self._after(t, base, now)

    def _finish(self, t, now):
        """（promise-04）这串重复的做完了：一共几次用完了 / 到了截止那天"""
        t["status"], t["ended"] = "done", float(now)
        t["end_why"] = "次数到了" if t.get("left") is not None and int(t.get("left") or 0) <= 0 else "到了截止的那天"
        self.log(f"#{t['n']}「{self._what(t, 30, str(t.get('what')))}」这串做完了（{t['end_why']}）")

    def add_promise(self, conv, umo, scene, who, who_name, what, say="", ask="", now=0.0):
        """记一件没说时间的答应 → (那件, "" / "dup") / (None, 为什么)"""
        who = str(who or "")
        what = str(what or "").strip()[:120]
        if not who or not what:
            return None, "不知道答应了谁什么"
        mine = self.pending("promise", who=who, conv=conv)
        for p in mine:
            if same_thing(p.get("what"), what):
                return p, "dup"
        for p in sorted(mine, key=lambda x: float(x.get("created") or 0))[: max(0, len(mine) - self.c["promise_max"] + 1)]:
            p["status"], p["ended"] = "expired", now  # 挂太多了：丢最早的（不然每次说话都提一长串）
        p = self._new("promise", conv, umo, scene, who, who_name, what, say, ask, who, now, "chat")
        p.update({"due": None, "shows": 0, "shown_at": 0.0})
        self.tasks.append(p)
        self._touch()
        self.log(f"记下 #{p['n']}（没说时间）：答应「{self._who(who_name, who)}」{self._what(p, 40)}")
        return p, ""

    def _new(self, kind, conv, umo, scene, who, who_name, what, say, ask, by, now, src):
        self.d["seq"] = int(self.d.get("seq") or 0) + 1
        return {
            "n": self.d["seq"],
            "kind": kind,
            "conv": str(conv or ""),
            "umo": str(umo or conv or ""),
            "scene": "group" if scene == "group" else "private",
            "who": str(who),
            "who_name": str(who_name or "")[:20],
            "by": str(by or who),
            "what": what,
            "say": str(say or "")[:80],
            "ask": str(ask or "")[-120:],
            "status": "pending",
            "created": float(now),
            "src": src,
            "tries": 0,
            "last_try": 0.0,
            "why": "",
            "hist": [],
            "apology": "",
        }

    # ───────── 改 ─────────
    def cancel(self, t, by="", now=0.0):
        """取消（还没做的、暂停着的都行）→ 取消了没有"""
        if not t or t.get("status") not in LIVE:
            return False
        t["status"], t["ended"], t["cancel_by"] = "cancelled", float(now), str(by or "")[:20]
        t.pop("draft", None)  # （11-27 复查）写好没发出去的那句作废：别让同一圈里的发送照着草稿发出去
        t.pop("snooze_from", None)
        t.pop("pause_until", None)
        self._touch()
        self.log(f"#{t['n']}「{self._what(t, 30, str(t.get('what')))}」取消了（{pv.by(by, self.mask) or '?'}）")
        return True

    def edit(self, t, due=None, what=None, now=0.0, by=""):
        """改时间 / 改内容 → (改好的, "") / (None, 为什么)"""
        if t and t.get("status") == "paused":
            return None, "这件暂停着：先恢复再改"
        if not t or t.get("status") != "pending":
            return None, "那件已经做完 / 取消了，或者没找到"
        if due is not None:
            if t.get("kind") != "task":
                return None, "没说时间的答应不能改时间"
            if float(due) < now - 60:
                return None, "新的时间已经过了"
            t["due"] = float(due)
            t.pop("base_due", None)  # 改了时间：重复的以后按新的钟点排（推迟过的那个「原来那次」作废）
            t.pop("snooze_from", None)  # 推迟的「撤销」也作废（改回去会把这次改的盖掉）
            if t.get("repeat") == "weekdays":
                t["due"] = first_weekday(t["due"], self.tz)
            if t.get("repeat") in ("monthly", "yearly"):
                t["dom"] = int(fmt(t["due"], self.tz, "%d"))
            t["tries"], t["last_try"], t["why"], t["next_try"] = 0, 0.0, "", 0.0
        if what:
            t["what"] = str(what).strip()[:120]
        t.pop("draft", None)  # 改过了：上次写好没发出去的那句不能再用
        self._touch()
        self.log(
            f"#{t['n']} 改了（{pv.by(by, self.mask) or '?'}）："
            + (when_text(t["due"], now, self.tz) + " " if t.get("due") else "")
            + self._what(t, 30, str(t.get("what")))
        )
        return t, ""

    def snooze(self, t, minutes, now=0.0, by=""):
        """推迟这一次几分钟（1～1440，从「排好的时间」和「现在」里晚的那个算起）→ (改好的, "") / (None, 为什么)。
        只挪这一次：重复的推迟以后，下一次还按原来的钟点排（base_due 记着原来那次）；写好没发出去的那句作废、重试从头算"""
        if t and t.get("status") == "paused":
            return None, "这件暂停着：先恢复再推迟"
        if not t or t.get("status") != "pending":
            return None, "那件已经做完 / 取消了，或者没找到"
        if t.get("kind", "task") != "task" or not t.get("due"):
            return None, "没说时间的答应不能推迟"
        try:
            m = int(minutes)
        except (TypeError, ValueError):
            m = 0
        if not 1 <= m <= SNOOZE_MAX:
            return None, f"推迟多少分钟：1～{SNOOZE_MAX}"
        due = float(t["due"])
        if t.get("repeat") and "base_due" not in t:
            t["base_due"] = due
        t["snooze_from"] = due  # 面板「撤销」：改回推迟前的这个点（只认最近这一次推迟）
        t["due"] = max(due, float(now)) + m * 60
        t["tries"], t["last_try"], t["why"], t["late_why"], t["next_try"] = 0, 0.0, "", "", 0.0
        t.pop("draft", None)
        self._touch()
        self.log(f"#{t['n']} 推迟了 {m} 分钟（{pv.by(by, self.mask) or '?'}）→ {when_text(t['due'], now, self.tz)}")
        return t, ""

    def unsnooze(self, t, now=0.0, by=""):
        """（v0.3.0）撤销刚才那次推迟：改回推迟前的那个点（那个点已经过了 → 马上去做，跟到点没发出去一样补）→ (那件, "") / (None, 为什么)。
        推迟以后又改过时间、做过了、暂停了 → 不认"""
        if not t or t.get("status") != "pending" or "snooze_from" not in t:
            return None, "这一件已经不是刚才推迟的那个样子了（发过了、改过时间或者暂停了）：要改就点「改时间」"
        try:
            back = float(t["snooze_from"])
        except (TypeError, ValueError):
            t.pop("snooze_from", None)
            return None, "原来的时间看不懂"
        t["due"] = back
        t.pop("snooze_from", None)
        if t.get("repeat") and float(t.get("base_due") or 0) == back:
            t.pop("base_due", None)  # 改回到原来那次：不再是「推迟过的」
        t["tries"], t["last_try"], t["why"], t["late_why"], t["next_try"] = 0, 0.0, "", "", 0.0
        t.pop("draft", None)
        self._touch()
        self.log(f"#{t['n']} 撤销了推迟（{pv.by(by, self.mask) or '?'}）→ {when_text(t['due'], now, self.tz)}")
        return t, ""

    def pause(self, t, now=0.0, by="", until=None):
        """暂停一件重复的（「每天提醒」停几天）→ (那件, "") / (None, 为什么)。暂停着：不到点、不清理、能取消、能恢复。
        （v0.3.0）until：暂停到几点（时间戳）—— 到点自己恢复（wake_paused）；不给 = 一直暂停（手动恢复）。
        已经暂停着的再给 until = 改成暂停到那个点（插件自己停掉的那种不行：要接着提醒就恢复）"""
        u = None
        if until is not None:
            try:
                u = float(until)
            except (TypeError, ValueError):
                return None, "暂停到几点看不懂"
            if u <= float(now):
                return None, "暂停到的时间已经过了"
        if t and t.get("status") == "paused":
            if u is None:
                return None, "已经暂停着了"
            if t.get("paused_by") == STOP_BY and t.get("pause_why"):
                return None, f"这件是插件自己停的（{t.get('pause_why')}）：要接着提醒就点「恢复」"
            t["pause_until"] = u
            self._touch()
            self.log(f"#{t['n']} 改成暂停到 {when_text(u, now, self.tz)}（{pv.by(by, self.mask) or '?'}）")
            return t, ""
        if not t or t.get("status") != "pending" or t.get("kind", "task") != "task":
            return None, "没找到还没做的到点的事"
        if not t.get("repeat"):
            return None, "只有重复的事能暂停（一次性的可以推迟或者取消）"
        t["status"], t["paused_at"], t["paused_by"] = "paused", float(now), str(by or "")[:20]
        if u is not None:
            t["pause_until"] = u
        else:
            t.pop("pause_until", None)
        t["tries"], t["last_try"], t["why"], t["late_why"], t["next_try"] = 0, 0.0, "", "", 0.0
        t.pop("draft", None)
        t.pop("snooze_from", None)
        self._touch()
        self.log(f"#{t['n']}「{self._what(t, 30, str(t.get('what')))}」暂停了（{pv.by(by, self.mask) or '?'}）"
                 + (f"，到 {when_text(u, now, self.tz)} 自己恢复" if u is not None else ""))
        return t, ""

    def resume(self, t, now=0.0, by=""):
        """恢复一件暂停着的 → (那件, "") / (None, 为什么)。排好的那次已经过了 → 排到下一次（中间那几次就算了）"""
        if not t or t.get("status") != "paused":
            return None, "这件没在暂停"
        due = float(t.get("due") or now)
        nxt = due
        if due <= now:
            base = float(t.get("base_due") or due)
            nxt = self._after(t, base, now) if t.get("repeat") else float(now) + 60
        try:
            u = float(t.get("until") or 0)
        except (TypeError, ValueError):
            u = 0.0
        if nxt is None or (u and nxt >= u):  # （promise-04）暂停着的时候过了截止：这串做完了，不再恢复
            for k in ("paused_at", "paused_by", "pause_why", "base_due", "pause_until"):
                t.pop(k, None)
            self._finish(t, now)
            self._touch()
            return None, "已经过了截止的那天：这串记成做完了，不用再恢复"
        if due <= now:
            t.pop("base_due", None)  # 推迟过的「原来那次」用掉了
        t["due"] = nxt
        t["status"] = "pending"
        for k in ("paused_at", "paused_by", "pause_why", "pause_until", "snooze_from"):
            t.pop(k, None)
        t["tries"], t["last_try"], t["why"], t["late_why"], t["next_try"] = 0, 0.0, "", "", 0.0
        self._touch()
        self.log(f"#{t['n']} 恢复了（{pv.by(by, self.mask) or '?'}）→ 下一次 {when_text(t['due'], now, self.tz)}")
        return t, ""

    def paused_until(self):
        """（v0.3.0）暂停到某个点、到点自己恢复的那几件（面板「这一阵」列它们，按到点先后）"""
        out = [t for t in self.paused() if _num(t.get("pause_until"))]
        return sorted(out, key=lambda t: (_num(t.get("pause_until")), t.get("n", 0)))

    def wake_paused(self, now, by="到点"):
        """（v0.3.0）暂停到某个点的：到点了 → 恢复（resume：排好的那次已经过了就排到下一次，中间过掉的几次不补）→
        [(那件, 恢复成了没有, 没恢复的原因)]（过了截止的那串记成做完了：恢复不成，原因写着）"""
        out = []
        for t in list(self.paused()):
            u = _num(t.get("pause_until"))
            if u and u <= now:
                r, why = self.resume(t, now, by=by)
                out.append((t, r is not None, why))
        return out

    # ───────── 到点 ─────────
    def due_now(self, now):
        """到点了、该去做的（上次没做成的，等到排好的下一次再试）"""
        return sorted(
            (t for t in self.pending("task") if float(t.get("due") or 0) <= now and now >= float(t.get("next_try") or 0)),
            key=lambda t: float(t["due"]),
        )

    # ───────── 写好的那句（重试只重发，不再叫模型）─────────
    @staticmethod
    def draft(t):
        """这一次（同一个 due）上次写好、没发出去的那句 → (话, 谁写的) / None"""
        d = t.get("draft")
        if isinstance(d, dict) and d.get("for") == t.get("due") and d.get("text"):
            return d["text"], d.get("by") or ""
        return None

    def save_draft(self, t, text, by=""):
        t["draft"] = {"for": t.get("due"), "text": str(text)[:2000], "by": str(by or "")}
        self._touch()

    def overdue(self, t, now):
        return now - float(t.get("due") or now) > float(self.c["grace_min"]) * 60

    @staticmethod
    def _series_due(t):
        """重复的排下一次从哪次算起：这一次推迟过（snooze）→ 原来那次（钟点不跟着挪），用掉就清；没推迟过 → 这一次"""
        base = t.pop("base_due", None)
        try:
            return float(base) if base else float(t["due"])
        except (TypeError, ValueError):
            return float(t["due"])

    def done(self, t, text="", now=0.0, by=""):
        """做成了：记一笔；重复的排到下一次（一共几次用完了 / 到了截止 → 这串做完了）。发的时候他刚取消了 → 不改回「做了」"""
        late = max(0.0, now - float(t.get("due") or now))
        t["hist"] = (t.get("hist") or [])[-19:] + [
            {"due": t.get("due"), "at": float(now), "ok": True, "text": str(text or "")[:200], "late": round(late), "by": by}
        ]
        t["tries"], t["last_try"], t["why"], t["late_why"], t["next_try"] = 0, 0.0, "", "", 0.0
        t.pop("draft", None)
        t.pop("snooze_from", None)  # 这一次做过了：推迟的「撤销」不再认
        series_end = False
        if t.get("status") == "pending":
            if t.get("repeat"):
                n = self._next(t, now)
                if n is None:
                    series_end = True
                else:
                    t["due"] = n
            else:
                t["status"], t["ended"] = "done", float(now)
        self._touch()
        lt = left_text(t, self.tz) if t.get("repeat") and t.get("status") == "pending" else ""
        self.log(
            f"#{t['n']} 做了：{self._what(t, 30, str(t.get('what')))} →「{self._who(t.get('who_name'), t.get('who'))}」"
            + (f"（晚了 {span(late)}）" if late >= 120 else "")
            + (f" 下一次 {when_text(t['due'], now, self.tz)}" + (f"（{lt}）" if lt else "")
               if t.get("repeat") and t.get("status") == "pending" and not series_end else "")
        )
        if series_end:
            self._finish(t, now)
        return t

    def failed(self, t, why, now=0.0, final=False, offline=False, retry_at=None):
        """这次没做成 → "retry"（宽限内接着试）/ "missed"（晚过宽限 / 明确发不了：记成没做成，欠一个道歉）。
        重试越隔越久（failure.retry_after）；offline = QQ 没连上（先密后疏）；retry_at = 指定几点再试（禁言到点）。
        final = 明确发不了（不是好友 / 被禁言 / 不在群里）：不再试"""
        before = t.get("why")
        t["tries"] = int(t.get("tries") or 0) + 1
        t["last_try"], t["why"] = float(now), str(why or "")[:60]
        t["late_why"] = t.get("late_why") or t["why"]  # 晚了的原因记第一个（开机前就过点了，就是「机器人没开着」）
        nxt = float(retry_at) if retry_at else float(now) + retry_after(t["tries"], offline)
        if not final and not self.overdue(t, nxt):
            t["next_try"] = nxt
            self._touch()
            if t["tries"] == 1 or t["why"] != before:  # 同一个原因只记第一次（不然一小时几十上百行）
                self.log(f"#{t['n']} 到点了但这次没做成（{why}）{span(nxt - now)}后再试")
            return "retry"
        # 没做成的原因：明确发不了的写这次的（不是好友 / 被禁言）；拖过宽限的写最早那个（机器人没开着 / QQ 没连上）
        why_missed = t["why"] if final else t["late_why"]
        t["hist"] = (t.get("hist") or [])[-19:] + [{"due": t.get("due"), "at": float(now), "ok": False, "why": why_missed}]
        t["apology"], t["apo_for"], t["apo_why"], t["apo_at"] = "owed", t.get("due"), why_missed, float(now)
        t.pop("draft", None)
        t.pop("snooze_from", None)
        series_end = False
        if t.get("repeat"):
            n = self._next(t, now)  # （promise-04）没做成的这一次也算一次（一共几次 / 到哪天为止照样往下数）
            t["tries"], t["last_try"], t["late_why"], t["next_try"] = 0, 0.0, "", 0.0
            if n is not None:
                t["due"] = n
            elif t.get("status") == "pending":
                series_end = True
        else:
            t["status"], t["ended"] = "missed", float(now)
        self._touch()
        self.log(f"#{t['n']}「{self._what(t, 30, str(t.get('what')))}」没做成（{why}）→ 记下了，他下次来找机器人时告诉它欠着一个道歉")
        if series_end:
            self._finish(t, now)
        return "missed"

    def stop(self, t, why, now=0.0):
        """（promise-10）被提醒的人不在这个群了（明确查到的）：重复的停掉 —— 暂停（不删：面板看得到原因、能恢复），
        停了 keep_days 天还没恢复就当取消（prune）。不是还没做的重复的 → 不动 → 停了没有"""
        if not t or t.get("status") != "pending" or t.get("kind", "task") != "task" or not t.get("repeat"):
            return False
        t["status"], t["paused_at"], t["paused_by"], t["pause_why"] = "paused", float(now), STOP_BY, str(why or "")[:60]
        t["tries"], t["last_try"], t["why"], t["late_why"], t["next_try"] = 0, 0.0, "", "", 0.0
        t.pop("draft", None)
        t.pop("snooze_from", None)
        t.pop("pause_until", None)  # 插件自己停的：不到点自己恢复（被提醒的人不在群了）
        self._touch()
        self.log(f"#{t['n']}「{self._what(t, 30, str(t.get('what')))}」停了（{why}）：面板里能看到、能恢复")
        return True

    def sweep(self, now):
        """开机：已经过点很久（超过宽限）的不补，直接记成没做成 → 返回这几件"""
        out = []
        for t in list(self.pending("task")):
            if float(t.get("due") or now) > now:
                continue
            if self.overdue(t, now):
                self.failed(t, OFFLINE_WHY, now, final=True)
                out.append(t)
            elif not t.get("late_why") and float(t.get("due") or now) < now - 60:
                t["late_why"] = OFFLINE_WHY  # 开机前就过点了（宽限内）：照常去补，补的时候告诉模型晚了是因为机器人没开着
                self._touch()
        return out

    # ───────── 每轮给模型看的 ─────────
    def state_for(self, uid, conv, now, admin=False):
        """答应过这个人、在这个对话里看得到的：还没做的 / 别处还有几件 / 刚做过的 / 欠着的道歉 / 没说时间的 / 没记上的 / 满没满"""
        uid = str(uid or "")
        out = {"here": [], "elsewhere": 0, "done": [], "apology": [], "promises": [], "notes": [], "full": 0}
        if not uid:
            return out
        hrs = float(self.c["done_note_hours"]) * 3600
        for t in self.tasks:
            if str(t.get("who")) != uid:
                continue
            here = seen_in(t.get("conv"), conv)
            kind = t.get("kind", "task")
            if t.get("status") == "pending" and kind == "task":
                if here:
                    out["here"].append(t)
                else:
                    out["elsewhere"] += 1  # 别的对话里答应的：只说有几件，不带内容（防重复答应，也不把私事带进群）
            if not here:
                continue
            last = (t.get("hist") or [{}])[-1]
            if kind == "task" and last.get("ok") and now - float(last.get("at") or 0) < hrs and last.get("by") != "panel":
                out["done"].append(t)
            if t.get("apology") == "owed":
                out["apology"].append(t)
            if kind == "promise" and t.get("status") == "pending" and self._prom_now(t, now):
                out["promises"].append(t)
        out["here"].sort(key=lambda t: float(t.get("due") or 0))
        out["here"] = out["here"][:6]
        out["notes"] = [x for x in self.d["notes"] if str(x.get("uid")) == uid and seen_in(x.get("conv"), conv)]
        pend = self.pending("task", by=uid)
        if not (admin and self.c["admin_unlimited"]) and len(pend) >= self.c["max_pending"]:
            out["full"] = len(pend)
        return out

    def _prom_now(self, p, now):
        if now - float(p.get("created") or 0) < float(self.c["promise_after_min"]) * 60:
            return False
        return now - float(p.get("shown_at") or 0) >= float(self.c["promise_gap_min"]) * 60

    def consume(self, uid, shown, now):
        """这一轮模型看过、话也发出去了：道歉算说过了、没说时间的答应提醒次数 +1、没记上的那几条说过了。
        只算这一轮真给它看过的（别的对话里的不动）"""
        shown = shown or {}
        ch = False
        for t in self.tasks:
            if str(t.get("who")) != str(uid):
                continue
            if t.get("n") in (shown.get("apo") or ()) and t.get("apology") == "owed":
                t["apology"], t["apo_told"] = "told", float(now)
                ch = True
            if t.get("n") in (shown.get("prom") or ()) and t.get("status") == "pending":
                t["shows"], t["shown_at"] = int(t.get("shows") or 0) + 1, float(now)
                ch = True
        ids = set(shown.get("notes") or ())
        if ids:
            keep = [x for x in self.d["notes"] if x.get("id") not in ids]
            if len(keep) != len(self.d["notes"]):
                self.d["notes"][:] = keep
                ch = True
        if ch:
            self._touch()
        return ch

    def note(self, uid, conv, text, now):
        """没记上 / 没改成：下次他来找机器人时让它知道（它可能已经跟人说了「记下了」）"""
        if not uid:
            return None
        self.d["seq_note"] = int(self.d.get("seq_note") or 0) + 1
        x = {"id": self.d["seq_note"], "uid": str(uid), "conv": str(conv or ""), "text": str(text)[:120], "t": float(now)}
        mine = [n for n in self.d["notes"] if n.get("uid") == str(uid)]
        if len(mine) >= 4:
            self.d["notes"].remove(mine[0])
        self.d["notes"].append(x)
        self._touch()
        return x

    # ───────── 清理 / 别人家的 AI ─────────
    @staticmethod
    def _owed_since(t):
        """欠着的这个道歉从什么时候欠起（apo_at；老存档没有 → 最近一次没做成的时刻 / 结束的时刻 / 那次的时间）"""
        last = next((h.get("at") for h in reversed(t.get("hist") or []) if isinstance(h, dict) and h.get("ok") is False), None)
        for v in (t.get("apo_at"), last, t.get("ended"), t.get("apo_for"), t.get("created")):
            try:
                if v:
                    return float(v)
            except (TypeError, ValueError):
                continue
        return 0.0

    def prune(self, now):
        keep_s = float(self.c["keep_days"]) * 86400
        pd, ps = float(self.c["promise_days"]) * 86400, int(self.c["promise_shows"])
        ch = False
        for p in self.pending("promise"):
            if now - float(p.get("created") or now) > pd or int(p.get("shows") or 0) >= ps:
                p["status"], p["ended"] = "expired", float(now)
                ch = True
        for t in self.tasks:
            # （promise-23⑦）欠着的道歉 30 天还没机会说（他一直没来找它）→ 过期：不再进给模型的状态；从这一刻起再留 keep_days 天
            if t.get("apology") == "owed" and now - self._owed_since(t) > APOLOGY_DAYS * 86400:
                t["apology"], t["apo_end"] = "expired", float(now)
                self.log(f"#{t['n']}「{self._what(t, 30, str(t.get('what')))}」欠着的道歉过了 {APOLOGY_DAYS} 天没机会说：不再提")
                ch = True
            # （promise-10）插件自己停掉的（被提醒的人不在群了），停了 keep_days 天还没人恢复 → 当取消（之后照常清理）
            if (t.get("status") == "paused" and t.get("paused_by") == STOP_BY and t.get("pause_why")
                    and now - float(t.get("paused_at") or now) > keep_s):
                t["status"], t["ended"], t["cancel_by"] = "cancelled", float(now), STOP_BY
                ch = True
        kept = [
            t
            for t in self.tasks
            if t.get("status") in LIVE  # 暂停着的跟还没做的一样留着（不然 keep_days 以后被清掉）
            or t.get("apology") == "owed"
            or now - max(float(t.get("ended") or t.get("created") or now), float(t.get("apo_end") or 0)) < keep_s
        ]
        if len(kept) != len(self.tasks):
            self.d["tasks"][:] = kept
            ch = True
        notes = [x for x in self.d["notes"] if now - float(x.get("t") or 0) < 3 * 86400]
        if len(notes) != len(self.d["notes"]):
            self.d["notes"][:] = notes
            ch = True
        if ch:
            self._touch()
        return ch

    def drop_person(self, uid, why, now):
        """这个号后来被认出是别人家的 AI：答应他的、他让定的，没做的（含暂停着的）都划掉"""
        out = []
        for t in self.pending(kind=None) + self.paused():
            if str(uid) in (str(t.get("who")), str(t.get("by"))):
                self.cancel(t, why, now)
                out.append(t)
        return out

    # ───────── 面板 ─────────
    def counts(self, now):
        today = day(now, self.tz)
        c = {"pending": 0, "promises": 0, "done_today": 0, "missed": 0, "apology": 0, "paused": 0}
        for t in self.tasks:
            k = t.get("kind", "task")
            if t.get("status") == "pending":
                c["pending" if k == "task" else "promises"] += 1
            if t.get("status") == "paused":
                c["paused"] += 1
            if t.get("status") == "missed":
                c["missed"] += 1
            if t.get("apology") == "owed":
                c["apology"] += 1
            c["done_today"] += sum(1 for h in t.get("hist") or [] if h.get("ok") and day(float(h.get("at") or 0), self.tz) == today)
        return c

    def view(self, t, now):
        x = {
            k: t.get(k)
            for k in (
                "n",
                "kind",
                "conv",
                "scene",
                "who",
                "who_name",
                "by",
                "what",
                "say",
                "ask",
                "due",
                "repeat",
                "via",
                "status",
                "created",
                "ended",
                "tries",
                "why",
                "apology",
                "apo_why",
                "shows",
                "src",
                "cancel_by",
                "paused_at",
                "paused_by",
                "pause_why",
                "pause_until",
                "snooze_from",
                "every",
                "left",
                "until",
                "end_why",
            )
        }
        x["status_text"] = STATUS_TEXT.get(t.get("status"), t.get("status"))
        if t.get("status") == "done" and ((t.get("hist") or [{}])[-1] or {}).get("by") == "said":
            x["status_text"] = SAID_DONE_TEXT
        x["repeat_text"] = repeat_text(t)
        x["left_text"] = left_text(t, self.tz) if t.get("repeat") else ""
        x["apology_text"] = APOLOGY_TEXT.get(t.get("apology") or "", "")
        x["when"] = when_text(t["due"], now, self.tz) if t.get("due") else "没说时间"
        x["hist"] = (t.get("hist") or [])[-5:]
        return x

    def snapshot(self, now, limit=60):
        pend = sorted(self.pending("task"), key=lambda t: float(t.get("due") or 0))
        proms = sorted(self.pending("promise"), key=lambda t: -float(t.get("created") or 0))
        held = sorted(self.paused(), key=lambda t: -float(t.get("paused_at") or 0))
        past = sorted(
            (t for t in self.tasks if t.get("status") not in LIVE),
            key=lambda t: -float(t.get("ended") or t.get("created") or 0),
        )
        return {
            "pending": [self.view(t, now) for t in pend[:limit]],
            "promises": [self.view(t, now) for t in proms[:limit]],
            "paused": [self.view(t, now) for t in held[:limit]],
            "past": [self.view(t, now) for t in past[:limit]],
            "counts": self.counts(now),
            "notes": list(self.d["notes"])[-20:],
        }


class Gap:
    """同一个地方（群 / 私聊）两条主动发的消息至少隔 gap 秒：一件一件发，不刷屏，也不容易被 QQ 风控"""

    def __init__(self, gap=20.0):
        self.gap = float(gap)
        self.last = {}

    def ok(self, dest, now):
        return now - self.last.get(dest, -1e18) >= self.gap

    def mark(self, dest, now):
        self.last[dest] = float(now)
        if len(self.last) > 300:  # 内存里别越攒越多：隔够了的反正不挡
            self.last = {k: v for k, v in self.last.items() if float(now) - v < self.gap}
