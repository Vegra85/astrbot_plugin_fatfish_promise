#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""面板的写操作和「/说到做到 试」的单测（不用装 AstrBot）：python tests/test_panel_ops.py [插件目录 默认上一层]
照 test_privacy.py 那套假 astrbot（多一个假的 astrbot.api.web.request：面板接口读 body）起插件，直接调 web_action / cmd：
  - （promise-12）edit：先回显「= 11-09 08:00」（不改），带 confirm 再来一次才改；看不懂 / 已经过了 / 太远 / 没说时间的答应 /
    暂停着的 → 一句人话的 error；snooze：1～1440 分钟；pause / resume：只对重复的；正在发的那件不让动（「正在发，稍后再改」）；
    不认识的 op、不在测试模式的 test_clock → 拒；暂停着的面板和指令都能取消；指令列表里标「暂停了」
  - 每次动了一件都记一条打码的审计（谁、在哪、做了什么；audit / op / ck），里面没有原号、没有名字
  - （promise-C7）preview：没 confirm 只回「要叫一次模型（今天还能预览 N 次）」、不叫模型；带 confirm 才写那句（不发、不改、
    不存 draft），算名额；连点两下只叫一次模型；full=1 的原样只在这次返回里
  - 「/说到做到 试 <编号>」：只在私聊里给 AstrBot 管理员；两步（带「确认」才叫模型）；结果回在私聊里（打码）
  - snapshot 带上暂停着的（paused / counts.paused）、到点那句用的哪个人格（speak_last）、预览的名额
号码都是编的 5 位以内的数（群 7001，人 10001 / 20002 / 90009），名字也是编的。
"""

import asyncio
import importlib
import json
import re
import shutil
import sys
import tempfile
import types
from datetime import datetime
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
LOGS = []
TMP = Path(tempfile.mkdtemp(prefix="promise_panel_ops_"))
PNAME = "astrbot_plugin_fatfish_promise"


class _Logger:
    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append("WARN " + str(m))

    def debug(self, m):
        LOGS.append("DEBUG " + str(m))


class _Filter:
    EventMessageType = types.SimpleNamespace(ALL="all")

    def __getattr__(self, name):
        def deco(*a, **k):
            return lambda fn: fn

        return deco


class Plain:
    def __init__(self, text=""):
        self.text = text


class At:
    def __init__(self, qq=""):
        self.qq = qq


class MessageChain:
    def __init__(self, chain=None):
        self.chain = list(chain or [])


class _RCT:
    STREAMING_FINISH = "streaming_finish"


class Star:
    def __init__(self, context):
        self.context = context


class StarTools:
    @staticmethod
    def get_data_dir(name):
        p = TMP / f"{name}_{len(list(TMP.iterdir()))}"
        p.mkdir(parents=True, exist_ok=True)
        return p


class _Req:
    """astrbot.api.web.request：面板接口读 POST 的 body（和 ?full=1）"""

    def __init__(self):
        self.query = {}
        self.body = {}

    async def json(self, default=None):
        return dict(self.body) if self.body is not None else default


REQ = _Req()


def _mod(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m
    return m


_comp = _mod("astrbot.api.message_components", Plain=Plain, At=At)
_api = _mod("astrbot.api", logger=_Logger(), AstrBotConfig=dict, message_components=_comp)
_mod("astrbot.api.event", AstrMessageEvent=object, ResultContentType=_RCT, filter=_Filter(), MessageChain=MessageChain)
_mod("astrbot.api.provider", ProviderRequest=object)
_mod("astrbot.api.star", Context=object, Star=Star, StarTools=StarTools)
_mod("astrbot.api.web", request=REQ)
_mod("astrbot", api=_api)
sys.path.insert(0, str(d.parent))
M = importlib.import_module(f"{d.name}.main")
ck = importlib.import_module(f"{d.name}.core.clock")

RES = []
BJ = ck.BEIJING
G1 = "napcat:GroupMessage:7001"
AMU, XC, BOSS, BOT = "10001", "20002", "90009", "60006"
NAMES = {AMU: "阿木", XC: "小橙", BOSS: "大刘"}
RAW_IDS = ("7001", AMU, XC, BOSS)
DAY = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


def leaks(text):
    s = str(text)
    return [x for x in RAW_IDS if re.search(rf"(?<!\d){x}(?!\d)", s)] + [x for x in NAMES.values() if x in s]


class Resp:
    def __init__(self, text):
        self.completion_text = text


class Ctx:
    def __init__(self):
        self.sent = []
        self.speak_calls = 0
        self.gate = None  # asyncio.Event：给了就等它（测「连点两下」）

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {"admins_id": [BOSS]}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        if "现在到点了" in str(prompt):
            self.speak_calls += 1
            if self.gate is not None:
                await self.gate.wait()
            return Resp("阿木，交作业的时间到啦")  # 模型写的那句里带着他的名字（真机上很常见）
        return Resp('{"items": []}')

    async def send_message(self, umo, chain):
        self.sent.append((umo, "".join(c.text for c in chain.chain if isinstance(c, Plain))))
        return True

    def register_web_api(self, *a, **k):
        pass


class Ev:
    def __init__(self, uid, gid="7001", text=""):
        self.uid, self.gid, self.message_str = uid, gid, text
        self.is_at_or_wake_command = True
        self._extra = {}
        self.message_obj = types.SimpleNamespace(raw_message=None)
        self.unified_msg_origin = f"napcat:GroupMessage:{gid}" if gid else f"napcat:FriendMessage:{uid}"
        self.no_llm = False

    def get_platform_id(self):
        return "napcat"

    def get_group_id(self):
        return self.gid

    def is_private_chat(self):
        return not self.gid

    def get_sender_id(self):
        return self.uid

    def get_self_id(self):
        return BOT

    def get_sender_name(self):
        return NAMES.get(self.uid, "")

    def is_admin(self):
        return self.uid == BOSS

    def get_extra(self, k, default=None):
        return self._extra.get(k, default)

    def set_extra(self, k, v):
        self._extra[k] = v

    def plain_result(self, text):
        return ("plain", text)

    def should_call_llm(self, v):
        self.no_llm = bool(v)


def plugin(conf=None, now=DAY):
    ctx = Ctx()
    p = M.FatfishPromise(ctx, conf if conf is not None else {})
    box = {"t": now}
    p.clock = lambda: box["t"]
    return p, ctx, box


async def act(p, **body):
    REQ.query, REQ.body = {}, dict(body)
    return await p.web_action()


def audits(p, op=None):
    return [e for e in p.store.data["events"] if e.get("audit") and (op is None or e.get("op") == op)]


async def main():
    print("[1 改时间（edit）：先回显，带 confirm 再来一次才改]")
    p, ctx, box = plugin()
    t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
    n, due0 = t["n"], t["due"]
    r = await act(p, op="edit", n=n, when="明早8点")
    dd = r.get("data") or {}
    check(r["status"] == "ok" and dd.get("need_confirm") and dd.get("echo") == "= 11-09 08:00" and t["due"] == due0 and not audits(p),
          "第一次：只回显「= 11-09 08:00」，不改、不记审计", r)
    check("明天 08:00" in dd.get("text", "") and "确认" in dd.get("text", ""), "回显里还写着相对时间（明天 08:00）、说明要确认", dd.get("text"))
    r = await act(p, op="edit", n=n, when="明早8点", confirm=True)
    dd = r.get("data") or {}
    check(r["status"] == "ok" and ck.fmt(t["due"], BJ, "%m-%d %H:%M") == "11-09 08:00" and (dd.get("result") or {}).get("text") == f"#{n} 改到 11-09 08:00 了"
          and any(x["n"] == n and x["when"] == "明天 08:00" for x in dd.get("pending") or []), "带 confirm：改了，回新的总览 + 这次做了什么", dd.get("result"))
    ev = audits(p, "edit")
    check(ev and ev[-1]["kind"] == "edit" and "面板里改了时间 → 11-09 08:00" in ev[-1]["text"] and p.masker.where(G1) in ev[-1]["text"]
          and "「阿*」" in ev[-1]["text"] and re.fullmatch(r"c:[a-z]{12}", ev[-1].get("ck", "")) and ev[-1].get("masked"),
          "记了一条审计：在哪（群#编号）、给谁（阿*）、谁（面板）、做了什么；带 audit / op / ck", ev[-1:])
    for when, want in (("", "改到什么时候"), ("乱七八糟", "没看懂这个时间"), ("2026-11-07 08:00", "已经过了"), ("明" * 41, "最多 40 个字"),
                       ("2028-01-01 08:00", "太远了")):
        r = await act(p, op="edit", n=n, when=when, confirm=True)
        check(r["status"] == "error" and want in r.get("message", "") and ck.fmt(t["due"], BJ, "%m-%d %H:%M") == "11-09 08:00",
              f"时间说法「{when[:12]}」→ 不改，回一句人话（{want}）", r)
    r = await act(p, op="edit", n=n, when="11-07 08:00")
    check(r["status"] == "ok" and (r["data"].get("echo") or "").startswith("= 2027-11-07"), "「11-07」被算成明年的：回显带上年份（确认之前看得出来）", r)
    pr, _ = p.table.add_promise(G1, G1, "group", AMU, "阿木", "帮他查天气", now=DAY)
    r = await act(p, op="edit", n=pr["n"], when="明早8点", confirm=True)
    check(r["status"] == "error" and "没说时间的答应不能改时间" in r["message"], "没说时间的答应：不能改时间", r)
    r = await act(p, op="edit", n=999, when="明早8点")
    check(r["status"] == "error" and "没找到" in r["message"], "没有这一件 → 没找到", r)

    print("\n[2 推迟（snooze）：1～1440 分钟，从排好的时间和现在里晚的那个算起]")
    d0 = t["due"]
    r = await act(p, op="snooze", n=n, minutes=10)
    check(r["status"] == "ok" and t["due"] == d0 + 600 and (r["data"].get("result") or {}).get("op") == "snooze", "推迟 10 分钟", r.get("data", {}).get("result"))
    check(audits(p, "snooze") and "推迟了 10 分钟" in audits(p, "snooze")[-1]["text"], "记了审计", audits(p, "snooze")[-1:])
    for m in (0, 1441, "十分钟", None, -5, 10.5, True, "nan", "inf"):
        r = await act(p, op="snooze", n=n, minutes=m)
        check(r["status"] == "error" and "1～1440" in r["message"] and t["due"] == d0 + 600, f"推迟 {m!r} 分钟 → 不改（1～1440 的整数）", r)
    r = await act(p, op="snooze", n=n, minutes="1440")
    check(r["status"] == "ok" and t["due"] == d0 + 600 + 86400, "字符串的「1440」也认（最多一天）")
    r = await act(p, op="snooze", n=n, minutes=5.0)
    check(r["status"] == "ok" and t["due"] == d0 + 600 + 86400 + 300, "5.0 也认（JSON 里的整数有时是小数写法）")
    t5, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他倒垃圾", DAY + 7200, now=DAY)
    r = await act(p, op="done", n=t5["n"])
    check(r["status"] == "ok" and t5["status"] == "done" and "标成做了" in audits(p, "done")[-1]["text"], "标做完照旧（也记审计）", r.get("message"))

    print("\n[3 暂停 / 恢复（只对重复的）；暂停着的面板、指令都能取消]")
    r = await act(p, op="pause", n=n)
    check(r["status"] == "error" and "只有重复的" in r["message"] and t["status"] == "pending", "一次性的不能暂停", r)
    dl, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "催他睡觉", ck.dt(DAY, BJ).replace(hour=23).timestamp(), repeat="daily", now=DAY)
    r = await act(p, op="pause", n=dl["n"])
    dd = r.get("data") or {}
    check(r["status"] == "ok" and dl["status"] == "paused" and [x["n"] for x in dd.get("paused") or []] == [dl["n"]] and dd["counts"]["paused"] == 1
          and dd["paused"][0]["status_text"] == "暂停了" and not leaks(json.dumps(dd["paused"], ensure_ascii=False)),
          "暂停：snapshot 的 paused 里有它（默认打码）、counts.paused = 1", dd.get("paused"))
    r = await act(p, op="snooze", n=dl["n"], minutes=10)
    check(r["status"] == "error" and "先恢复" in r["message"], "暂停着的不能推迟（先恢复）", r)
    box["t"] = DAY + 3 * 86400
    r = await act(p, op="resume", n=dl["n"])
    check(r["status"] == "ok" and dl["status"] == "pending" and ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-11 23:00"
          and "恢复了 → 下一次 11-11 23:00" in audits(p, "resume")[-1]["text"], "恢复：排好的那次过了 → 排到下一次", ck.fmt(dl["due"], BJ, "%m-%d %H:%M"))
    r = await act(p, op="resume", n=dl["n"])
    check(r["status"] == "error" and "没在暂停" in r["message"], "没在暂停的不能恢复", r)
    await act(p, op="pause", n=dl["n"])
    r = await act(p, op="done", n=dl["n"])
    check(r["status"] == "error" and "先恢复" in r["message"] and dl["status"] == "paused", "暂停着的不能标做完（先恢复，或者直接取消）", r)
    txt = p.cmd_text(Ev(AMU), "", "")
    check(f"#{dl['n']}" in txt and "（暂停了）" in txt, "指令「/说到做到」：暂停着的照列，标着「暂停了」", txt)
    txt = p.cmd_text(Ev(AMU), "取消", str(dl["n"]))
    check("取消了" in txt and dl["status"] == "cancelled", "指令能取消暂停着的", txt)
    d2, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "每天提醒他喝水", box["t"] + 3600, repeat="daily", now=box["t"])
    await act(p, op="pause", n=d2["n"])
    r = await act(p, op="cancel", n=d2["n"])
    check(r["status"] == "ok" and d2["status"] == "cancelled" and "取消了" in audits(p, "cancel")[-1]["text"], "面板能取消暂停着的（记审计）", r.get("message"))
    r = await act(p, op="done", n=d2["n"])
    check(r["status"] == "error", "取消了的不能再标做完")

    print("\n[4 正在发的那件不让动；不认识的操作拒掉]")
    t2, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他收衣服", box["t"] + 7200, repeat="daily", now=box["t"])
    p.runner.firing.add(t2["n"])
    for op, extra in (("edit", {"when": "明早8点", "confirm": True}), ("snooze", {"minutes": 10}), ("pause", {}), ("preview", {"confirm": True})):
        due = t2["due"]
        r = await act(p, op=op, n=t2["n"], **extra)
        check(r["status"] == "error" and "正在发" in r["message"] and t2["due"] == due and t2["status"] == "pending", f"{op}：正在发 → 「正在发，稍后再改」", r)
    p.runner.firing.discard(t2["n"])
    check(ctx.speak_calls == 0, "（正在发时点预览：没叫模型）")
    for body in ({"op": "删库"}, {"op": ""}, {"op": "test_clock", "offset": 100}, {}):
        r = await act(p, **body)
        check(r["status"] == "error" and "不认识的操作" in r["message"], f"不认识的操作 {body!r} → 拒（test_clock 只在测试模式）", r)

    print("\n[5 预览（preview）：两步、不发不改、算名额、连点只跑一次]")
    p, ctx, box = plugin()
    t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
    before = json.dumps(t, ensure_ascii=False, sort_keys=True)
    r = await act(p, op="preview", n=t["n"])
    dd = r.get("data") or {}
    check(r["status"] == "ok" and dd.get("need_confirm") and dd.get("left") == 20 and "今天还能预览 20 次" in dd.get("text", "") and ctx.speak_calls == 0,
          "没 confirm：只回「要叫一次模型（今天还能预览 20 次）」，不叫模型", dd)
    r = await act(p, op="preview", n=t["n"], confirm=True)
    pv_ = (r.get("data") or {}).get("preview") or {}
    check(r["status"] == "ok" and pv_.get("ok") and pv_.get("text") == "阿*，交作业的时间到啦" and pv_.get("way") == "group" and ctx.speak_calls == 1,
          "带 confirm：写了那句（默认打码：他的名字只留第一个字）", pv_)
    check(json.dumps(t, ensure_ascii=False, sort_keys=True) == before and not ctx.sent and t.get("draft") is None,
          "不发、不改 due / tries、不存 draft（这件事一个字段都没动）")
    check(p.ledger.used("preview", now=box["t"]) == 1 and r["data"]["left"] == 19 and p.snapshot()["spend"]["preview"]["used"] == 1
          and p.snapshot()["spend"]["speak"]["used"] == 1, "算名额：预览 1 次（也算进到点那句的总数），今天还能预览 19 次", p.snapshot()["spend"])
    check(not leaks(json.dumps(r["data"], ensure_ascii=False)) and pv_.get("conv") == p.masker.where(G1), "预览的返回默认打码（在哪 / 给谁是编号）", pv_)
    ev = audits(p, "preview")
    check(ev and "面板里预览了到点那句（不发）" in ev[-1]["text"] and not leaks(ev[-1]["text"]), "记了审计（打码）", ev[-1:])
    REQ.query, REQ.body = {}, {"op": "preview", "n": t["n"], "confirm": True, "full": 1}
    r = await p.web_action()
    pv_ = r["data"]["preview"]
    check(pv_["text"] == "阿木，交作业的时间到啦" and pv_["conv"] == G1 and pv_["who"] == AMU
          and not [e for e in p.store.data["events"] if leaks(e["text"])] and not [x for x in LOGS if leaks(x)],
          "full=1：这次的返回里给原样；事件、日志里照样没有原号和名字", pv_)
    ctx.gate = asyncio.Event()
    n0 = ctx.speak_calls

    async def click():
        return await act(p, op="preview", n=t["n"], confirm=True)

    first = asyncio.ensure_future(click())
    for _ in range(5):
        await asyncio.sleep(0)
    second = await click()
    ctx.gate.set()
    first = await first
    check(first["status"] == "ok" and second["status"] == "error" and "正在预览" in second["message"] and ctx.speak_calls == n0 + 1,
          "同一件事连点两下：只叫一次模型（第二下回「正在预览」）", (first.get("status"), second))
    ctx.gate = None
    p2, ctx2, _ = plugin({"tasks": {"enable": False}})
    t9, _ = p2.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
    r = await act(p2, op="preview", n=t9["n"], confirm=True)
    check(r["status"] == "error" and "到点的事关着" in r["message"] and ctx2.speak_calls == 0, "到点的事关着：不预览", r)

    print("\n[6 「/说到做到 试 <编号>」：只在私聊里给 AstrBot 管理员、两步确认、结果回在私聊里]")
    p, ctx, box = plugin()
    t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
    n = str(t["n"])
    txt = await p.cmd_try(Ev(BOSS), n, "确认")
    check("私聊" in txt and ctx.speak_calls == 0, "群里发（就算是 AstrBot 管理员、带了确认）：叫他私聊发，不叫模型", txt)
    txt = await p.cmd_try(Ev(AMU, gid=""), n, "确认")
    check("只给 AstrBot 管理员" in txt and ctx.speak_calls == 0, "私聊里、不是 AstrBot 管理员：不给用", txt)
    txt = await p.cmd_try(Ev(BOSS, gid=""), n, "")
    check("要叫一次模型" in txt and "今天还能预览 20 次" in txt and f"/说到做到 试 {n} 确认" in txt and ctx.speak_calls == 0,
          "第一步：只说要花一次模型、今天还能预览几次、怎么确认", txt)
    outs = [x async for x in p.cmd(Ev(BOSS, gid=""), "试", n, "确认")]
    txt = outs[0][1] if outs else ""
    check(ctx.speak_calls == 1 and "到点会在群里 @ 他：阿*，交作业的时间到啦" in txt and p.masker.where(G1) in txt and "人格" in txt
          and "今天还能预览 19 次" in txt and not leaks(txt) and not ctx.sent,
          "带「确认」：叫一次模型，结果回在私聊里（打码：在哪是编号、他的名字只留第一个字），没发出去", txt)
    ev = audits(p, "preview")
    check(ev and "管理员「大*」在私聊里用指令预览了到点那句" in ev[-1]["text"] and not leaks(ev[-1]["text"]), "记了审计（谁、在哪、做了什么，打码）", ev[-1:])
    check(t.get("draft") is None and t["tries"] == 0 and t["status"] == "pending", "指令预览也不存 draft、不改 tries")
    txt = await p.cmd_try(Ev(BOSS, gid=""), "999", "确认")
    check("没找到还没做的到点的事" in txt, "编号不对：没找到", txt)
    pr, _ = p.table.add_promise(G1, G1, "group", AMU, "阿木", "帮他查天气", now=DAY)
    check("没找到还没做的到点的事" in await p.cmd_try(Ev(BOSS, gid=""), str(pr["n"]), "确认") and ctx.speak_calls == 1, "没说时间的答应不能预览")
    txt = p.cmd_text(Ev(BOSS), "乱写", "")
    check("/说到做到 试 <编号>" in txt, "AstrBot 管理员的用法里有「私聊里 /说到做到 试 <编号>」", txt)
    check("试" not in p.cmd_text(Ev(AMU), "乱写", ""), "普通群友的用法里没有")
    p3, ctx3, _ = plugin({"basic": {"private": False}})
    t3, _ = p3.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
    txt = await p3.cmd_try(Ev(BOSS, gid=""), str(t3["n"]), "确认")
    check("这里不归说到做到管" in txt and ctx3.speak_calls == 0, "关了私聊：私聊里的指令照旧回「这里不归说到做到管」（跟别的指令一样）", txt)

    print("\n[7 snapshot：暂停着的、到点那句用的哪个人格、预览的名额]")
    p, ctx, box = plugin()
    snap = p.snapshot()
    check(snap["paused"] == [] and snap["counts"]["paused"] == 0 and snap["speak_last"] is None and snap["spend"]["preview_left"] == 20
          and snap["spend"]["speak"]["pool"] == ["speak", "preview"], "新键：paused / counts.paused / speak_last / 预览的名额", {k: snap.get(k) for k in ("paused", "speak_last")})
    t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 60, now=DAY)
    box["t"] = DAY + 65
    await p.runner.round()
    sl = p.snapshot()["speak_last"] or {}
    check(t["status"] == "done" and sl.get("model") == "fake" and sl.get("persona_how") == "none" and sl.get("history") == 0
          and p.store.data["stats"].get("speak_last") == sl, "真到点写了一句：记下用的模型 / 人格（这个假 AstrBot 没有人格）/ 带了几句聊天，存档里也有", sl)
    check(not leaks(json.dumps(p.snapshot(), ensure_ascii=False)), "默认的 snapshot 里照样没有原号和名字")

    print("\n[8 （promise-C2）临时醒着：面板看得到「还剩 x 分钟」，「让它回来」= 彻底结束（不再接着睡）]")
    p, ctx, box = plugin()
    r, _ = p.holds.declare(G1, G1, "group", "sleep", "我去睡了", 120, now=DAY)
    box["t"] = DAY + 600
    p.holds.gate(G1, "group", AMU, "阿木", True, False, False, "帮我看看这个", box["t"])
    snap = p.snapshot()
    aw = snap["holds"].get("awake") or []
    check(len(aw) == 1 and aw[0]["id"] == r["id"] and aw[0]["text"] == "临时醒着，还剩 10 分钟" and aw[0]["by"] == "阿*"
          and not leaks(json.dumps(aw, ensure_ascii=False)) and snap["holds"]["live"] == [],
          "snapshot：holds.awake 里有这条（谁叫的只留第一个字、在哪是编号）；live 里没有", aw)
    full = p.snapshot(full=True)["holds"]["awake"]
    check(full and full[0]["by"] == "阿木" and full[0]["conv"] == G1, "full=1：原样")
    r2 = await act(p, op="end_hold", id=r["id"])
    ev = [e for e in audits(p, "end_hold")]
    check(r2["status"] == "ok" and not p.holds.awake(G1, box["t"]) and not r2["data"]["holds"]["awake"] and ev and p.masker.where(G1) in ev[-1]["text"]
          and not leaks(ev[-1]["text"]), "面板「让它回来」（end_hold 这条的编号）：临时醒着结束，审计写着在哪（打码）", (r2.get("message"), ev[-1:]))
    box["t"] = DAY + 600 + 700
    await p.runner.round()
    check(not p.holds.live(G1, box["t"]), "结束以后：到点也不再接着睡")
    r3 = await act(p, op="end_hold", id=r["id"])
    check(r3["status"] == "error", "再点一次：没有了 → 报错（照旧）", r3)

    print("\n[9 （第 7 批 promise-09）risk_clear：手动解除 QQ 风控的整号暂停（两步：先说会解除哪个，带 confirm 才解除）]")
    p, ctx, box = plugin()
    r = await act(p, op="risk_clear")
    check(r["status"] == "error" and "没有" in r["message"], "没暂停着：报错（不记审计）", r)
    p.circuit.hit("napcat", DAY)
    cu = p.circuit.hit("napcat", DAY + 60)
    box["t"] = DAY + 120
    snap = p.snapshot()
    check(snap["risk"] and snap["risk"][0]["platform"] == "napcat" and snap["risk"][0]["until"] == int(cu) and not leaks(json.dumps(snap["risk"])),
          "snapshot.risk：暂停到几点（面板黄条用；没有号码）", snap["risk"])
    r = await act(p, op="risk_clear")
    dd = r.get("data") or {}
    check(r["status"] == "ok" and dd.get("need_confirm") and dd.get("platforms") == ["napcat"] and "暂停到" in dd.get("text", "")
          and p.circuit.until("napcat", box["t"]) == cu and not audits(p, "risk_clear"), "第一次：只说会解除哪个、本来暂停到几点（不改、不记审计）", dd)
    r = await act(p, op="risk_clear", confirm=True)
    ev = audits(p, "risk_clear")
    check(r["status"] == "ok" and p.circuit.until("napcat", box["t"]) == 0 and (r["data"].get("result") or {}).get("platforms") == ["napcat"]
          and ev and "手动解除了 QQ 风控的暂停" in ev[-1]["text"] and all(x["until"] == 0 and x["opens"] == 1 for x in r["data"]["risk"]),
          "带 confirm：解除了（记一条审计），回新的总览（risk 里只剩「暂停过 1 次」）", (r.get("data", {}).get("result"), ev[-1:], r["data"]["risk"]))
    check((await act(p, op="risk_clear", confirm=True))["status"] == "error", "再点一次：没有要解除的 → 报错")
    p, ctx, box = plugin({"tasks": {"risk_pause_min": 30}})
    t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 600, now=DAY)
    p.circuit.hit("napcat", box["t"])
    p.circuit.hit("napcat", box["t"] + 1)
    box["t"] = DAY + 700
    await p.runner.round()
    check(t["status"] == "pending" and t["why"] == "QQ 风控，主动发消息暂停着" and t["next_try"] == p.circuit.until("napcat", box["t"])
          and not ctx.sent and ctx.speak_calls == 0,
          "暂停着（配成 30 分钟）：到点的事不叫模型、不发，改到暂停结束", (t.get("why"), ctx.sent))
    await act(p, op="risk_clear", platform="napcat", confirm=True)
    t["next_try"] = 0.0
    box["t"] = DAY + 760
    await p.runner.round()
    check(t["status"] == "done" and ctx.sent and ctx.speak_calls == 1, "手动解除以后：下一圈照常写、照常发", (t["status"], ctx.sent))


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
