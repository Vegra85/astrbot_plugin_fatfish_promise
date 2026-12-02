#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隐私打码的单测（不用装 AstrBot）：python tests/test_privacy.py [插件目录 默认上一层]
照 test_hooks.py 那套假 astrbot 起插件，走一遍真的钩子和后台：记事、记约束、挡人、叫醒、指令、到点去做，
再用这里编的号码和名字逐个搜（鱼力max 统一做法一.2、四.4）：
  - 默认的面板 snapshot JSON、群里和私聊的指令回复、「最近发生的」、假 logger 收到的日志里一个都没有；
  - 带 full=1 的 snapshot（面板「显示完整号码」）里有：照老名字给原值，另加 raw_id / raw_name；
    打开那一下记一行不带号码的日志，一直开着轮询不再写；
  - 升级前记的「最近发生的」（那会儿没打码）默认也按打码显示；
  - （11-29 v0.2.1）盐只存插件自己的数据目录（插件市场规则）：两个实例（= 两个插件）各存各的、编号不一样；
    老版本留下的 fatfish_common/ 那份盐不读、不删、不改；plugin_data 下除了插件自己的目录不建别的；
  - initialize 给插件专属 logger 装上日志兜底、terminate 摘掉；拿到的是全局 logger 就不碰；
  - （11-27 promise-13）没记上的原因都记成事件：reject（核对没通过 / 抽取超时）、skip（对方是别人家的 AI）、
    yield（让给了 AstrBot 自带的定时任务）都带 cat 和打码的人键 uk / 对话键 ck，字里没有原号、没有名字。
号码都是编的 5 位以内的数（群 7001 / 7002，人 10001 / 20002 / 30003 / 90009），名字也是编的。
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
TMP = Path(tempfile.mkdtemp(prefix="promise_privacy_"))
PNAME = "astrbot_plugin_fatfish_promise"


class _Logger:
    """astrbot.api 的 logger（插件里所有日志都从这儿出去）：连 debug 也收着，一起搜"""

    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append("WARN " + str(m))

    def debug(self, m):
        LOGS.append("DEBUG " + str(m))


class _PluginLogger:
    """AstrBot 给每个插件的专属 logger（Star.logger）：只看装没装、摘没摘日志兜底"""

    def __init__(self, name):
        self.name = name
        self.filters = []

    def addFilter(self, f):
        self.filters.append(f)

    def removeFilter(self, f):
        if f in self.filters:
            self.filters.remove(f)


class _Filter:
    EventMessageType = types.SimpleNamespace(ALL="all")  # main.py 在 import 时就写 filter.EventMessageType.ALL（入口闸门）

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
        self.logger = _PluginLogger(f"astrbot.plugin.{PNAME}")


class StarTools:
    @staticmethod
    def get_data_dir(name):
        p = TMP / f"{name}_{len(list(TMP.iterdir()))}"
        p.mkdir(parents=True, exist_ok=True)
        return p


class _Req:
    """astrbot.api.web.request：面板接口里读 ?full=1 和 POST 的 body"""

    def __init__(self):
        self.query = {}
        self.body = {}

    async def json(self, default=None):
        return self.body if self.body is not None else default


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
G1, G2 = "napcat:GroupMessage:7001", "napcat:GroupMessage:7002"
AMU, XC, LW, BOSS, BOT = "10001", "20002", "30003", "90009", "60006"
P_AMU, P_XC = f"napcat:FriendMessage:{AMU}", f"napcat:FriendMessage:{XC}"
NAMES = {AMU: "阿木", XC: "小橙", LW: "老王", BOSS: "大刘"}
RAW_IDS = ("7001", "7002", AMU, XC, LW, BOSS)
RAW_NAMES = tuple(NAMES.values())
DAY = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


def leaks(text):
    """文本里还剩哪些测试用的号码（整个数，不算时间戳里碰巧连着的几位）和名字"""
    s = str(text)
    out = [x for x in RAW_IDS if re.search(rf"(?<!\d){x}(?!\d)", s)]
    return out + [x for x in RAW_NAMES if x in s]


class Resp:
    def __init__(self, text):
        self.completion_text = text


class Ctx:
    def __init__(self):
        self.sent = []
        self.reply = '{"items": []}'

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {"admins_id": [BOSS]}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        if "现在到点了" in str(prompt):
            return Resp("阿木，交作业的时间到啦")  # 模型写的那句里带着他的名字（真机上很常见）
        return Resp(self.reply)

    async def send_message(self, umo, chain):
        self.sent.append((umo, "".join(c.text for c in chain.chain if isinstance(c, Plain))))
        return True

    def register_web_api(self, *a, **k):
        pass


class Res:
    def __init__(self, text):
        self.chain = [Plain(text)]
        self.result_content_type = None

    def is_llm_result(self):
        return True


class Ev:
    def __init__(self, uid, text="", gid="7001", directed=True, reply=None, raw=None):
        self.uid, self.gid, self.message_str = uid, gid, text
        self.is_at_or_wake_command = directed
        self._extra = {}
        self._res = Res(reply) if reply is not None else None
        self.stopped = False
        self.message_obj = types.SimpleNamespace(raw_message=raw)
        self.unified_msg_origin = f"napcat:GroupMessage:{gid}" if gid else f"napcat:FriendMessage:{uid}"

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

    def stop_event(self):
        self.stopped = True

    def get_result(self):
        return self._res

    def clear_result(self):
        self._res = None

    def plain_result(self, text):
        return ("plain", text)

    def should_call_llm(self, v):
        pass


def onebot(uid, role, gid):
    return {"post_type": "message", "message_type": "group", "group_id": int(gid), "user_id": int(uid),
            "sender": {"user_id": int(uid), "nickname": NAMES.get(uid, ""), "card": "", "role": role}}


def plugin(conf=None, now=DAY):
    ctx = Ctx()
    p = M.FatfishPromise(ctx, conf if conf is not None else {})
    box = {"t": now}
    p.clock = lambda: box["t"]
    return p, ctx, box


async def drain(p):
    for _ in range(5):
        jobs = list(p.runner.jobs)
        if not jobs:
            break
        await asyncio.gather(*jobs, return_exceptions=True)


async def scenario():
    """走一遍：返回 (插件, 指令回复们)"""
    p, ctx, box = plugin()
    # 1. 阿木在群 1 约了明早 8 点；机器人那句里叫了他的名字，还说了要去睡（后台抽一次：记事 + 记约束；有一项抽错了，不记）
    bot = "好的阿木 明早8点提醒你交作业 我先去睡了"
    ctx.reply = json.dumps({"items": [
        {"type": "task", "what": "提醒他交作业", "when": "明早8点", "repeat": "", "via": "", "quote": "好的阿木 明早8点提醒你交作业"},
        {"type": "hold", "kind": "sleep", "minutes": None, "quote": "我先去睡了"},
        {"type": "promise", "what": "帮阿木查天气", "quote": "这句机器人没说过"},
    ]}, ensure_ascii=False)
    await p.after_sent(Ev(AMU, "明早8点提醒我交作业", reply=bot))
    await drain(p)
    # 2. 睡着时老王没叫它 → 挡下（日志）；小橙 @ 它 → 叫醒（事件 + 日志）
    box["t"] = DAY + 600
    await p.gate(Ev(LW, "今天好冷", directed=False))
    box["t"] = DAY + 900
    await p.gate(Ev(XC, "你醒醒"))
    # 3. 别的几件：小橙私聊里的、老王在群 2 的；群 2 里还「不理老王」；一条没记上的（给模型看的，里面带名字）
    p.table.add_task(P_XC, P_XC, "private", XC, "小橙", "提醒他吃药", DAY + 7200, via="private", now=DAY)
    t3, _ = p.table.add_task(G2, G2, "group", LW, "老王", "提醒他收快递", DAY + 5400, now=DAY)
    p.holds.declare(G2, G2, "group", "ignore", "不理你了老王", 60, who=LW, who_name="老王", now=box["t"])
    p.table.note(AMU, G1, "你答应他的「提醒阿木喝水」没记上：时间没看懂", DAY)
    # 4. 指令：大刘（AstrBot 管理员）在群里、私聊里看全部；阿木看自己的；小橙是群 2 的群管：取消老王那件、叫醒
    replies = {
        "群里全部": p.cmd_text(Ev(BOSS), "全部", ""),
        "私聊全部": p.cmd_text(Ev(BOSS, gid=""), "全部", ""),
        "看自己的": p.cmd_text(Ev(AMU), "", ""),
        "私聊看自己的": p.cmd_text(Ev(AMU, gid=""), "", ""),
        "群管取消": p.cmd_text(Ev(XC, gid="7002", raw=onebot(XC, "admin", "7002")), "取消", str(t3["n"])),
        "群管叫醒": p.cmd_text(Ev(XC, gid="7002", raw=onebot(XC, "admin", "7002")), "叫醒", ""),
    }
    # 5. 到点去做（模型写的那句里带着他的名字）
    t1 = next(t for t in p.table.pending() if t["what"] == "提醒他交作业")
    box["t"] = float(t1["due"]) + 5
    await p.runner.round()
    await drain(p)
    return p, ctx, replies


async def main():
    print("[1 走一遍：记事、记约束、挡人、叫醒、指令、到点去做]")
    p, ctx, replies = await scenario()
    tasks = {t["what"]: t for t in p.table.tasks}
    check(tasks.get("提醒他交作业", {}).get("status") == "done" and ctx.sent and "阿木" in ctx.sent[-1][1],
          "（准备）到点发出去了：发出去的那句照原样（@ 的人、名字都在，群里本来就看得到）", (tasks.keys(), ctx.sent))
    ends = {(b["conv"], b["how"]) for b in p.holds.d["hist"]}
    check(tasks.get("提醒他收快递", {}).get("status") == "cancelled" and "取消了" in replies["群管取消"]
          and "1 条（去睡 / 少说这类）结束了" in replies["群管叫醒"] and {(G2, "off"), (G1, "woke")} <= ends,
          "（准备）群 2 的群管取消了老王那件、叫醒了群 2；群 1 的觉被小橙叫醒了", (replies, ends))
    check(not [x for x in LOGS if x.startswith("WARN")], "整个过程没有出错的日志", [x for x in LOGS if x.startswith("WARN")])

    print("\n[2 日志、「最近发生的」、指令回复里没有原号、没有名字]")
    bad = [(x, leaks(x)) for x in LOGS if leaks(x)]
    check(LOGS and not bad, f"假 logger 收到的 {len(LOGS)} 行日志里一个都没有", bad[:6])
    check(any("记下 #" in x for x in LOGS) and any("做了" in x for x in LOGS), "e2e 认的日志格式还在（「记下 #」「做了」）")
    check(any("「阿*」" in x for x in LOGS) and any(p.masker.where(G1) in x for x in LOGS), "日志里的人写成「阿*」、对话写成群#编号")
    evs = list(p.store.data["events"])
    bad = [(e["text"], leaks(e["text"])) for e in evs if leaks(e["text"])]
    check(len(evs) >= 6 and not bad, f"「最近发生的」{len(evs)} 条（存档里的原文）一个都没有", bad[:6])
    check(all(e.get("masked") for e in evs), "这一版记的都带 masked 标记（面板据此分辨老版本没打码的）")
    kinds = {e["kind"] for e in evs}
    check({"add", "hold", "woke", "cmd", "done"} <= kinds, f"几种事件都走到了：{sorted(kinds)}")
    bad = {k: leaks(v) for k, v in replies.items() if leaks(v)}
    check(not bad, "指令回复（群里全部、私聊全部、看自己的、群管取消 / 叫醒）一个都没有", (bad, replies))
    check("阿*" in replies["群里全部"] and "群#" in replies["私聊全部"] and "人#" in replies["私聊全部"],
          "群里全部写「阿*」；私聊全部写群# / 人# 编号", replies)
    check("提醒他交作业" in replies["看自己的"] and "吃药" not in replies["群里全部"], "（对照）该列的照样列：只是打码，不是不说")

    print("\n[3 面板 snapshot：默认打码；full=1 才给原值]")
    snap = p.snapshot()
    js = json.dumps(snap, ensure_ascii=False)
    check(not leaks(js), "默认的 snapshot JSON 里一个都没有", leaks(js))
    for k in ("pending", "past", "promises", "holds", "counts", "events", "now", "now_text", "tz", "caps", "test", "offset"):
        if k not in snap:
            check(False, f"老键 {k} 还在")
    check(all(k in snap for k in ("pending", "past", "promises", "counts", "events", "now", "now_text", "tz", "caps", "test", "offset"))
          and {"live", "hist"} <= set(snap["holds"]) and snap["full"] is False, "老键一个没少（e2e 和面板在读），多了一个 full=False")
    t1 = next(t for t in snap["past"] if t["n"] == tasks["提醒他交作业"]["n"])
    check(t1["conv"] == p.masker.gid("7001") and t1["who"] == p.masker.uid(AMU) and t1["who_name"] == "阿*" and t1["by"] == p.masker.uid(AMU),
          "一件事：在哪 / 给谁 / 谁让定的 都是编号，名字只留第一个字", {k: t1.get(k) for k in ("conv", "who", "who_name", "by")})
    check("阿*" in t1["say"] and "阿*" in t1["hist"][-1]["text"] and "raw_id" not in t1, "它说的话、到点发的那句里他的名字也只留第一个字；默认不带 raw_id",
          (t1["say"], t1["hist"][-1]))
    xc = next(t for t in snap["pending"] + snap["past"] if t["what"] == "提醒他吃药")
    check(xc["conv"] == p.masker.where(P_XC) and xc["conv"].startswith("私聊"), "私聊里答应的：在哪写成「私聊（人#编号）」", xc["conv"])
    lw = next(t for t in snap["past"] if t["what"] == "提醒他收快递")
    check(lw["cancel_by"] == "小*（指令）", "谁取消的：名字只留第一个字", lw["cancel_by"])
    hist = snap["holds"]["hist"]
    check(any(b["by"] == "小*" and b["conv"] == p.masker.gid("7001") for b in hist), "约束的历史：谁叫醒的、在哪都打码", hist)
    check(any(b.get("who_name") == "老*" and "老王" not in b.get("say", "") for b in hist), "「不理老王」那条：被晾的人名字只留第一个字", hist)
    check(snap["notes"] and all(set(x) == {"id", "text", "t"} for x in snap["notes"]), "「没记上」那几条：去掉 uid / conv", snap["notes"])

    full = p.snapshot(full=True)
    fj = json.dumps(full, ensure_ascii=False)
    check(all(x in fj for x in (AMU, XC, LW, "阿木", "小橙", "老王", G1, P_XC)) and full["full"] is True,
          "full=1：原号、名字、对话原文都在", leaks(fj))
    f1 = next(t for t in full["past"] if t["n"] == t1["n"])
    check(f1["conv"] == G1 and f1["who"] == AMU and f1["who_name"] == "阿木" and f1["raw_id"] == AMU and f1["raw_name"] == "阿木",
          "full=1：照老名字给原值，另加 raw_id / raw_name", {k: f1.get(k) for k in ("conv", "who", "who_name", "raw_id", "raw_name")})
    check(any(b["by"] == "小橙" for b in full["holds"]["hist"]) and next(t for t in full["past"] if t["what"] == "提醒他收快递")["cancel_by"] == "小橙（指令）",
          "full=1：谁叫醒的、谁取消的也是原样")
    check("阿木" in p.store.data["table"]["tasks"][0]["who_name"] and p.store.data["table"]["tasks"][0]["who"] == AMU,
          "存档里照旧存原号、原名（到点要 @ 他、私聊发他）")
    check(json.dumps(p.snapshot(), ensure_ascii=False) == js or not leaks(json.dumps(p.snapshot(), ensure_ascii=False)),
          "取过一次 full 之后，默认的照样打码（没改到存档里的东西）")

    print("\n[4 面板接口：?full=1 打开那一下记一行日志（不带号码），一直开着轮询不再写]")
    n0 = sum("面板打开了完整号码显示" in x for x in LOGS)
    REQ.query = {"full": "1"}
    r1 = await p.web_state()
    r2 = await p.web_state()
    lines = [x for x in LOGS if "面板打开了完整号码显示" in x]
    check(r1["status"] == "ok" and r1["data"]["full"] and AMU in json.dumps(r1["data"], ensure_ascii=False) and len(lines) - n0 == 1,
          "带 ?full=1：给原值；打开那一下记了一行，第二次轮询不再写", lines)
    check(lines and not re.search(r"\d", lines[-1].replace("[说到做到]", "")), "那行日志不带号码", lines[-1:])
    REQ.query = {}
    r3 = await p.web_state()
    check(r3["data"]["full"] is False and not leaks(json.dumps(r3["data"], ensure_ascii=False)), "不带 full：又是打码的")
    p._full_logged -= 3600  # 过了一阵子再打开
    REQ.query = {"full": "true"}
    await p.web_state()
    check(sum("面板打开了完整号码显示" in x for x in LOGS) - n0 == 2, "关了再打开：再记一行")
    REQ.query, REQ.body = {}, {"op": "end_hold", "id": "没有这一条"}
    r = await p.web_action()
    check(r["status"] == "error", "（面板操作照旧：不认识的这一条报错）", r)

    print("\n[5 升级前记的「最近发生的」：那会儿没打码，默认显示时打一遍；full=1 看原文]")
    p.store.data["events"] += [
        {"t": int(DAY), "kind": "woke", "text": f"{G1}「阿木」把它叫回来了（有人找它就醒）"},
        {"t": int(DAY), "kind": "cmd", "text": "群 7002 管理员用指令让它回来了"},
        {"t": int(DAY), "kind": "cancel", "text": "#9 取消了（「老王」说不用了）"},
        {"t": int(DAY), "kind": "hold_end", "text": f"{P_XC} 我先潜了 到点结束"},
    ]
    snap = p.snapshot()
    old = [e["text"] for e in snap["events"][:4]]
    check(not leaks(json.dumps(snap["events"], ensure_ascii=False)), "老的几条默认也打码了", old)
    check(p.masker.gid("7001") + "「阿*」" in old[-1] and p.masker.gid("7002") in old[-2] and "「老*」" in old[-3]
          and p.masker.where(P_XC) in old[-4], "对话换成编号、「」里的名字只留第一个字", old)
    check(f"{G1}「阿木」" in json.dumps(p.snapshot(full=True)["events"], ensure_ascii=False), "full=1：老的那几条给原文")

    print("\n[5b 只拿来去重的键存编码：硬睡档「已经跟谁说过一声」]")
    ph, hctx, hbox = plugin({"wake": {"mode": "hard"}})
    ph.holds.declare(G1, G1, "group", "sleep", "我先睡了", None, now=DAY)
    hbox["t"] = DAY + 600
    for t in ("在吗", "人呢"):
        await ph.gate(Ev(AMU, t))
        await drain(ph)
    told = json.dumps(ph.holds.d.get("told"), ensure_ascii=False)
    check(len(hctx.sent) == 1 and ph.holds.d.get("told") and not leaks(told) and G1 not in told,
          "硬睡档挡住阿木两次：系统提示照样只发一次；存档里「告诉过谁」的键是编码，没有群号、QQ 号", (hctx.sent, told))

    print("\n[6 （11-29 v0.2.1）盐只存插件自己的数据目录：各存各的，老的 fatfish_common 不读、不删]")
    p2, _, _ = plugin()
    own = p.data_dir / "fishkit_mask_salt.txt"
    check(own.exists() and (p2.data_dir / "fishkit_mask_salt.txt").exists() and not (TMP / "fatfish_common").exists(),
          "盐在插件自己的数据目录里（data/plugin_data/<插件名>/fishkit_mask_salt.txt）；没建 fatfish_common/", sorted(x.name for x in TMP.iterdir()))
    check(p.data_dir != p2.data_dir and p2.masker.uid(AMU) != p.masker.uid(AMU) and p2.masker.gid("7001") != p.masker.gid("7001"),
          "两个实例（两个数据目录 = 两个插件）各用各的盐：同一个人、同一个群编号不一样", (p.masker.uid(AMU), p2.masker.uid(AMU)))
    again = M.fk.Masker.from_dir(p.data_dir)  # 重启以后：同一个数据目录再读一遍
    check(not again.ephemeral and again.uid(AMU) == p.masker.uid(AMU) and again.gid("7001") == p.masker.gid("7001"),
          "同一个数据目录再读一遍（重启）：编号跟原来一样")
    check(p.masker.uid(AMU) != p.masker.uid(XC) and not leaks(p.masker.uid(AMU)), "不同的人编号不同；编号里没有原号")
    old_dir = TMP / "fatfish_common"
    old_dir.mkdir()
    old_salt = old_dir / "fishkit_mask_salt.txt"
    old_salt.write_text("old-shared-salt-from-v0.2.0-abcdefghijklmnop", encoding="utf-8")
    old_mt = old_salt.stat().st_mtime_ns
    p4, _, _ = plugin()
    old_mk = M.fk.Masker("old-shared-salt-from-v0.2.0-abcdefghijklmnop")
    check(p4.masker.uid(AMU) != old_mk.uid(AMU) and p4.masker.gid("7001") != old_mk.gid("7001")
          and (p4.data_dir / "fishkit_mask_salt.txt").read_text(encoding="utf-8").strip() != old_salt.read_text(encoding="utf-8").strip(),
          "老装的人 plugin_data/fatfish_common/ 里有盐：不读（自己目录里新建一份，编号跟老的不一样）")
    check(old_salt.read_text(encoding="utf-8") == "old-shared-salt-from-v0.2.0-abcdefghijklmnop" and old_salt.stat().st_mtime_ns == old_mt
          and [x.name for x in old_dir.iterdir()] == ["fishkit_mask_salt.txt"], "老的那份不删、不改，那个目录里也没多出东西")
    # 老目录留着（假 get_data_dir 按 TMP 里有几项起名，删了会让后面的实例撞上同一个目录）；最后一节再看一遍它没被动过

    print("\n[7 日志兜底：initialize 装上、terminate 摘掉；全局 logger 不碰]")
    await p2.initialize()
    check([getattr(f, "name", "") for f in p2.logger.filters] == ["fishkit_scrub"], "initialize：插件专属 logger 上装了一个兜底", p2.logger.filters)
    await p2.initialize()
    check(len(p2.logger.filters) == 1, "再 initialize 一次（热重载）：还是只有一个")
    await p2.terminate()
    check(not p2.logger.filters, "terminate：摘掉了")
    p3, _, _ = plugin()
    p3.logger = _PluginLogger("astrbot")
    await p3.initialize()
    check(not p3.logger.filters, "拿到的是全局的 astrbot logger：不往上装（不然别的插件、AstrBot 自己的日志都被改了）")
    await p3.terminate()
    await reasons()
    await woke_resume()
    print("\n[10 （11-29 v0.2.1）plugin_data 下只有插件自己的目录：这里起过的每个实例都只写它自己那个]")
    old_dir = TMP / "fatfish_common"  # 第 6 节故意放的「老装的人留下的共用盐」
    ents = [x for x in TMP.iterdir() if x != old_dir]  # 假的 StarTools.get_data_dir 给的都是 TMP/<插件名>_<几>：TMP 就是 plugin_data
    extra = [x.name for x in ents if not (x.is_dir() and x.name.startswith(PNAME + "_"))]
    check(len(ents) >= 5 and not extra, f"临时 plugin_data 里另外 {len(ents)} 项都是插件自己的数据目录，没有别的目录或文件", extra)
    check([x.name for x in old_dir.iterdir()] == ["fishkit_mask_salt.txt"]
          and (old_dir / "fishkit_mask_salt.txt").read_text(encoding="utf-8") == "old-shared-salt-from-v0.2.0-abcdefghijklmnop",
          "第 6 节放的老 fatfish_common/：后面起的实例也没读写它（还是那一个文件、内容没变）")


async def woke_resume():
    print("\n[9 （11-27 复查 6）默认档叫醒 → 没人找接着睡 → 到点：约束历史里中间叫醒它的人（woke_by）也打码]")
    for who, name_seen in ((XC, "小橙"), ("40004", "")):  # 后一个：没有昵称（存的是号）
        p, ctx, box = plugin()
        p.holds.declare(G1, G1, "group", "sleep", "我去睡了", 120, now=DAY)
        box["t"] = DAY + 600
        await p.gate(Ev(who, "醒醒"))  # 小橙 @ 它：临时醒 10 分钟
        box["t"] = DAY + 600 + 11 * 60
        await p.runner.round()  # 10 分钟没人找：接着睡（记着中间是谁叫醒的）
        box["t"] = DAY + 200 * 60
        await p.runner.round()  # 到点结束：进历史
        await drain(p)
        raw_hist = [b for b in p.holds.d["hist"] if b.get("resumed")]
        snap = p.snapshot()
        hist = [b for b in snap["holds"]["hist"] if b.get("resumed")]
        js = json.dumps(snap, ensure_ascii=False)
        label = "有昵称" if name_seen else "没昵称（存的是号）"
        check(raw_hist and raw_hist[-1].get("woke_by") == (name_seen or who) and hist,
              f"（准备，{label}）叫醒 → 接着睡 → 到点：历史里记着中间是谁叫醒的", raw_hist)
        want = p.masker.name(name_seen) if name_seen else p.masker.uid(who)
        check(hist and hist[-1].get("woke_by") == want and who not in js and (not name_seen or name_seen not in js),
              f"回退检查（{label}）：面板默认的 state 里 woke_by 打码成「{want}」，JSON 里搜不到测试名字 / 号码（复查实测：以前原样带出完整群友名）",
              (hist[-1:] if hist else None, leaks(js)))
        full = p.snapshot(full=True)
        fh = [b for b in full["holds"]["hist"] if b.get("resumed")]
        check(fh and fh[-1].get("woke_by") == (name_seen or who), f"full=1（{label}）：woke_by 照给原值", fh[-1:] if fh else None)


class _AiGuard:
    """认 AI 插件的公开方法：老王是别人家的 AI"""

    def is_bot(self, uid):
        return str(uid) == LW

    def is_human(self, uid):
        return False


class AiCtx(Ctx):
    def get_registered_star(self, name):
        return types.SimpleNamespace(activated=True, star_cls=_AiGuard()) if name == "astrbot_plugin_fatfish_aiguard" else None


class SlowCtx(Ctx):
    """抽取模型一直不回（超时）"""

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        await asyncio.sleep(3)
        return Resp(self.reply)


class _Tool:
    def __init__(self, name):
        self.name = name


class _Res:
    def __init__(self, text):
        self.content = [types.SimpleNamespace(type="text", text=text)]


async def reasons():
    print("\n[8 没记上的都记成事件（promise-13）：reject / skip / yield 带 cat 和打码的人键 / 对话键，没有原号、没有名字]")
    task = {"type": "task", "what": "提醒阿木交作业", "when": "明早8点", "repeat": "", "via": "", "quote": "好的阿木 明早8点提醒你交作业"}
    bot, ask = "好的阿木 明早8点提醒你交作业", "明早8点提醒我交作业"
    n0 = len(LOGS)
    ctx = AiCtx()
    p = M.FatfishPromise(ctx, {})
    p.clock = lambda: DAY
    ctx.reply = json.dumps({"items": [task, {"type": "promise", "what": "帮阿木查天气", "quote": "这句机器人没说过"}]}, ensure_ascii=False)
    # 1. 老王（别人家的 AI）跟它约了明早 8 点：不去认（不花钱），记一条 skip
    await p.after_sent(Ev(LW, ask, reply="好的老王 明早8点提醒你交作业"))
    # 2. 阿木：模型这一轮用 future_task 定了明早 8 点 →（v0.3.0）这一轮整个交给 AstrBot：不去认，记一条 yield
    e = Ev(AMU, ask, reply=bot)
    await p.on_tool(e, _Tool("future_task"), {"action": "create", "run_once": True, "run_at": "2026-11-09T08:00:00+08:00", "note": "提醒阿木交作业"},
                    _Res("Scheduled future task abc (active_agent_task) one-time at 2026-11-09 08:00:00+08:00."))
    await p.on_deco(e)
    await p.after_sent(e)
    await drain(p)
    # 2b. 阿木另一轮（这一轮没定 future_task）：模型抄的那句机器人没说过 → reject（cat=quote）
    ctx.reply = json.dumps({"items": [{"type": "promise", "what": "帮阿木查天气", "quote": "这句机器人没说过"}]}, ensure_ascii=False)
    await p.after_sent(Ev(AMU, "等会帮我查下天气", reply="好的阿木 等会帮你查天气"))
    await drain(p)
    # 3. 小橙：抽取超时（抽取模型一直不回）→ reject（cat=timeout）
    sctx = SlowCtx()
    ps = M.FatfishPromise(sctx, {"extract": {"timeout_sec": 1}})
    ps.clock = lambda: DAY
    await ps.after_sent(Ev(XC, ask, reply="好的小橙 明早8点提醒你交作业"))
    await drain(ps)
    evs_p = [x for x in p.store.data["events"] if x["kind"] in ("reject", "skip", "yield")]
    evs_ps = [x for x in ps.store.data["events"] if x["kind"] == "reject"]
    evs = evs_p + evs_ps
    got = {(x["kind"], x.get("cat")) for x in evs}
    check({("skip", "ai"), ("yield", "future_task"), ("reject", "quote"), ("reject", "timeout")} <= got,
          "四种都记了：别人家的 AI（skip/ai）、交给 AstrBot 的定时任务（yield/future_task）、抄的话对不上（reject/quote）、抽取超时（reject/timeout）", sorted(got))
    check(not p.table.pending() and not ps.table.pending(), "（准备）三件都没进表")
    keys_ok = all(re.fullmatch(r"u:[a-z]{12}", x.get("uk", "")) and re.fullmatch(r"c:[a-z]{12}", x.get("ck", "")) for x in evs)
    # （11-29 v0.2.1）p 和 ps 是两个实例 = 两个数据目录、两份盐：各自的事件按各自的打码器对
    check(evs_p and evs_ps and keys_ok and {x["uk"] for x in evs if x["kind"] == "skip"} == {p.masker.key("u", LW)}
          and all(x["ck"] == p.masker.key("c", G1) for x in evs_p) and all(x["ck"] == ps.masker.key("c", G1) for x in evs_ps)
          and all(x["uk"] == ps.masker.key("u", XC) for x in evs_ps),
          "每条都带人键 uk / 对话键 ck（masker.key：12 个字母，没有数字），按人、按对话分得开", [(x["kind"], x.get("uk"), x.get("ck")) for x in evs])
    bad = [(x["text"], leaks(x["text"])) for x in evs if leaks(x["text"])]
    check(not bad and all(x.get("masked") for x in evs), "这几条事件的字里没有原号、没有名字（名字只留第一个字），都带 masked 标记", bad or [x["text"] for x in evs])
    check(any("「好的老* 明早8点提醒你交作业」" in x["text"] for x in evs) and any("「好的阿* 明早8点提醒你交作业」" in x["text"] for x in evs),
          "字里带着它那句的前 20 个字（里面的名字也只留第一个字）", [x["text"] for x in evs])
    js = json.dumps(p.snapshot()["events"], ensure_ascii=False) + json.dumps(ps.snapshot()["events"], ensure_ascii=False)
    check(not leaks(js), "面板默认的「最近发生的」里也没有", leaks(js))
    bad = [(x, leaks(x)) for x in LOGS[n0:] if leaks(x)]
    check(not bad, f"这一段的 {len(LOGS) - n0} 行日志里也没有", bad[:4])


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
