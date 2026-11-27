#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给兄弟插件用的接口（promise-C3，统一做法一.6）单测（不用装 AstrBot）：python tests/test_api.py [插件目录 默认上一层]
FatfishPromise 上的四个同步公开方法（不调模型、不抛异常，出错返回 None）：
  - away(umo)：这个对话里正在生效的「人不在」约束 → {kind, name, say（截短、长数字打掉）, until, text} / None
  - fishkit_status(umo)：人不在 → {"may_speak": False, "why": "它说过去睡了（到 HH:MM）"} / None
  - heard(umo, text)：兄弟插件替它发出去的一句 → 跟它自己说的话走同一套（句尾的「我去睡了」马上记上 + 规则筛中了后台抽），
    只认约束、不记到点的事和答应；同一句 60 秒里只认一次 → True / False；出错 → None
  - fishkit_heard(umo, text, by, kind)：同 heard
umo 照 conv_of 的口径：群、开了会话隔离的「QQ号_群号」都算这个群，私聊算那个人；看不懂 → None。
另外用 fishkit 的 family_may_speak / family_heard 配一个假 context（get_registered_star 给回本插件）真调一遍。
号码都是编的 5 位以内的数（群 7001，人 10001 / 20002 / 90009），名字也是编的。
"""

import asyncio
import importlib
import json
import shutil
import sys
import tempfile
import types
from datetime import datetime
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
LOGS = []
TMP = Path(tempfile.mkdtemp(prefix="promise_api_"))


class _Logger:
    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append("WARN " + str(m))

    def debug(self, m):
        LOGS.append("DEBUG " + str(m))


class _Filter:
    """假的 filter：装饰器原样放行（main.py 在 import 时就写 filter.EventMessageType.ALL：给它一个）"""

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
_mod("astrbot", api=_api)
sys.path.insert(0, str(d.parent))
M = importlib.import_module(f"{d.name}.main")
ck = importlib.import_module(f"{d.name}.core.clock")
FK = M.fk

RES = []
BJ = ck.BEIJING
AMU, XC, BOSS = "10001", "20002", "90009"
G1, P1 = "napcat:GroupMessage:7001", "napcat:FriendMessage:10001"
U_GROUP, U_ISO, U_PRIV = "napcat:GroupMessage:7001", "napcat:GroupMessage:10001_7001", "napcat:FriendMessage:10001"
NIGHT = datetime(2026, 11, 8, 23, 40, tzinfo=BJ).timestamp()
DAY = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


class Resp:
    def __init__(self, text):
        self.completion_text = text


class Ctx:
    """假的 AstrBot context：get_registered_star 给回本插件（fishkit 的 family_* 按名字找兄弟插件）"""

    def __init__(self):
        self.prompts, self.reply, self.me = [], '{"items": []}', None

    def get_registered_star(self, name):
        return self.me if name == M.PLUGIN_NAME else None

    def get_config(self, umo=None):
        return {"admins_id": [BOSS]}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None, contexts=None):
        self.prompts.append(str(prompt))
        return Resp(self.reply)

    async def send_message(self, umo, chain):
        return True

    def register_web_api(self, *a, **k):
        pass


def plugin(conf=None, now=NIGHT):
    ctx = Ctx()
    p = M.FatfishPromise(ctx, conf if conf is not None else {})
    box = {"t": now}
    p.clock = lambda: box["t"]
    ctx.me = types.SimpleNamespace(activated=True, star_cls=p)
    return p, ctx, box


def items(*xs):
    return json.dumps({"items": list(xs)}, ensure_ascii=False)


async def drain(p):
    for _ in range(5):
        jobs = list(p.runner.jobs)
        if not jobs:
            break
        await asyncio.gather(*jobs, return_exceptions=True)


HOLD_SLEEP = {"type": "hold", "kind": "sleep", "minutes": None, "quote": "我先去睡了"}
TASK = {"type": "task", "what": "提醒他交作业", "when": "明早8点", "repeat": "", "via": "", "quote": "明早8点提醒你交作业"}


async def main():
    print("[1 away / fishkit_status：这个对话里它在不在]")
    p, ctx, box = plugin()
    check(p.away(U_GROUP) is None and p.fishkit_status(U_GROUP) is None, "没有约束：away / fishkit_status 都是 None")
    rec, _ = p.holds.declare(G1, G1, "group", "sleep", "我去睡了 找我打 12345", None, now=NIGHT)
    box["t"] = NIGHT + 60
    a = p.away(U_GROUP)
    hm = ck.fmt(rec["until"], BJ, "%H:%M")
    check(isinstance(a, dict) and a["kind"] == "sleep" and a["name"] == "睡觉" and a["until"] == rec["until"] and "12345" not in a["say"]
          and "[号]" in a["say"] and hm in a["text"] and "12345" not in a["text"],
          "群里它说了去睡：{kind, name, say（长数字打掉）, until, text}", a)
    check(p.away(U_ISO) == a, "开了会话隔离（「QQ号_群号」）的 umo：算这个群（「我去睡了」说的是整个群）", p.away(U_ISO))
    check(p.away(U_PRIV) is None and p.away("napcat:GroupMessage:7002") is None, "私聊、别的群：不在约束里 → None")
    st = p.fishkit_status(U_ISO)
    check(st == {"may_speak": False, "why": f"它说过去睡了（到 {hm}）"}, "fishkit_status：人不在 → may_speak False、原因写它说过去睡了（到几点）", st)
    p.holds.declare(P1, P1, "private", "lurk", "先潜了", 20, now=NIGHT + 60)
    check((p.away(U_PRIV) or {}).get("kind") == "lurk" and "潜水了" in (p.fishkit_status(U_PRIV) or {}).get("why", ""), "私聊里潜水了：私聊的 umo 认得出")
    p.holds.declare(G1, G1, "group", "quiet", "我少说两句", None, now=NIGHT + 60)
    check(p.away(U_GROUP)["kind"] == "sleep", "少说两句不算「人不在」（只给睡 / 离开 / 潜水）")
    for bad in ("", None, "乱写的", "napcat:GroupMessage:", "napcat:OtherMessage:7001", 12345):
        check(p.away(bad) is None and p.fishkit_status(bad) is None, f"umo 看不懂（{bad!r}）：None，不报错")
    box["t"] = rec["until"] + 1
    check(p.away(U_GROUP) is None, "到点了：None")

    print("\n[2 默认档被叫醒以后临时醒着：不算「人不在」（这期间照常）]")
    p, ctx, box = plugin()
    p.holds.declare(G1, G1, "group", "sleep", "我去睡了", None, now=NIGHT)
    box["t"] = NIGHT + 1200
    p.holds.gate(G1, "group", AMU, "阿木", True, False, False, "帮我看看这个", box["t"])
    check(p.holds.awake(G1, box["t"]) is not None and p.away(U_GROUP) is None and p.fishkit_status(U_GROUP) is None,
          "临时醒着：away / fishkit_status 都是 None（兄弟插件这几分钟照常）")

    print("\n[3 关着 / 不归它管：None]")
    for label, conf in (("总开关关着", {"basic": {"enabled": False}}), ("约束关着", {"hold": {"enable": False}}),
                        ("不在「只在这些群管」里", {"basic": {"groups": ["7002"]}})):
        p, ctx, box = plugin(conf)
        p.holds.d["holds"].append({"id": "h1", "kind": "sleep", "conv": G1, "umo": G1, "scene": "group", "say": "我去睡了", "t0": NIGHT,
                                   "until": NIGHT + 3600, "plan": "", "who": "", "who_name": "", "calls": [], "n": 0})
        box["t"] = NIGHT + 60
        check(p.away(U_GROUP) is None and p.fishkit_status(U_GROUP) is None, f"{label}：None")

    print("\n[4 出错：返回 None，不抛异常]")
    p, ctx, box = plugin()
    p.holds.declare(G1, G1, "group", "sleep", "我去睡了", None, now=NIGHT)
    box["t"] = NIGHT + 60

    def boom(*a, **k):
        raise RuntimeError("坏了")

    p.holds.gone = boom
    try:
        got = (p.away(U_GROUP), p.fishkit_status(U_GROUP))
        ok = got == (None, None)
    except Exception as e:  # noqa: BLE001
        ok, got = False, repr(e)
    check(ok, "away / fishkit_status 里面出错：None（不抛）", got)
    p._instant = boom
    try:
        got = (p.heard(U_GROUP, "我先去睡了"), p.fishkit_heard(U_GROUP, "我先去睡了", by="alive", kind="closing"))
        ok = got == (None, None)
    except Exception as e:  # noqa: BLE001
        ok, got = False, repr(e)
    check(ok, "heard / fishkit_heard 里面出错：None（不抛）", got)

    print("\n[5 heard：兄弟插件替它发的一句，跟它自己说的走同一套（只认约束）]")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(TASK, HOLD_SLEEP)
    r = p.heard(U_ISO, "好 明早8点提醒你交作业 我先去睡了")
    live = p.holds.live(G1, DAY + 1)
    check(r is True and len(live) == 1 and live[0].get("provisional") and live[0]["kind"] == "sleep" and live[0]["umo"] == U_ISO,
          "句尾的「我先去睡了」：马上记上（不等抽取；开了会话隔离的 umo 也记到这个群）", (r, live))
    await drain(p)
    live = p.holds.live(G1, DAY + 1)
    check(len(ctx.prompts) == 1 and len(live) == 1 and not live[0].get("provisional") and not p.table.pending() and not p.table.pending("promise"),
          "后台抽了一次：确认约束；同一句里的「明早8点提醒你」不记（没有对方）", (ctx.prompts, live, p.table.pending()))
    check(p.heard(U_ISO, "好 明早8点提醒你交作业 我先去睡了") is False and len(ctx.prompts) == 1, "同一句 60 秒里再报一次：不再认、不再花钱")
    box["t"] = DAY + 120
    ctx.reply = items(TASK)
    check(p.heard(U_GROUP, "好 明早8点提醒你交作业") is False and len(ctx.prompts) == 1, "只是答应了到点的事（没说要走）：不认、不调模型（heard 只认约束）")
    ctx.reply = items({"type": "hold", "kind": "quiet", "minutes": None, "quote": "我少说两句"})
    check(p.heard(U_GROUP, "那我少说两句") is True, "「少说两句」规则筛得中：交给后台抽")
    await drain(p)
    check(p.holds.has(G1, "quiet", DAY + 121), "抽回来：记上少说两句")
    ctx.reply = items({"type": "hold", "kind": "ignore", "minutes": None, "quote": "哼 不理你了"})
    p.heard(U_GROUP, "哼 不理你了")
    await drain(p)
    check(not p.holds.has(G1, "ignore", DAY + 122), "「不理你了」：不记（兄弟插件报的这句没有对方）")
    n0 = len(ctx.prompts)
    check(p.heard(U_GROUP, "LLM 响应错误: 我先去睡了") is False and len(ctx.prompts) == n0, "AstrBot 的报错文案：不是它说的话，不认")
    check(p.heard(U_GROUP, "") is False and p.heard(U_GROUP, "   ") is False and p.heard("乱写的", "我先去睡了") is False, "空的 / umo 看不懂：False")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items()
    p.heard(U_PRIV, "那我先去吃饭了 一会儿见")
    live = p.holds.live(P1, DAY + 1)
    check(len(live) == 1 and live[0]["kind"] == "away" and live[0]["scene"] == "private", "私聊的 umo：记到私聊这个对话（先按规则记上「离开」）", live)
    await drain(p)
    check(not p.holds.live(P1, DAY + 2), "抽取说没有：撤掉（跟它自己说的一样）")
    for label, conf in (("约束关着", {"hold": {"enable": False}}), ("总开关关着", {"basic": {"enabled": False}}), ("不归它管的群", {"basic": {"groups": ["7002"]}})):
        p, ctx, box = plugin(conf, DAY)
        check(p.heard(U_GROUP, "我先去睡了") is False and not p.holds.d["holds"] and not ctx.prompts, f"{label}：heard 不认（False）")
    p, ctx, box = plugin({"hold": {"instant": False}}, DAY)
    ctx.reply = items(HOLD_SLEEP)
    check(p.heard(U_GROUP, "好 我先去睡了") is True and not p.holds.live(G1, DAY + 1), "关了 hold.instant：不马上记，交给后台抽")
    await drain(p)
    check(p.holds.live(G1, DAY + 1), "抽回来再记")

    print("\n[6 fishkit 的 family_may_speak / family_heard：配假的 context 真调到本插件]")
    p, ctx, box = plugin()
    check(FK.family_may_speak(ctx, umo=U_GROUP, user_id=AMU) == (True, "", ""), "没有约束：family_may_speak 说可以")
    rec, _ = p.holds.declare(G1, G1, "group", "sleep", "我去睡了", None, now=NIGHT)
    box["t"] = NIGHT + 60
    ok, why, who = FK.family_may_speak(ctx, umo=U_ISO, user_id=AMU)
    check(not ok and who == "promise" and "它说过去睡了" in why and ck.fmt(rec["until"], BJ, "%H:%M") in why,
          "它说了去睡：兄弟插件主动开口之前问 family_may_speak → 说不行（原因：它说过去睡了，到几点）", (ok, why, who))
    check(FK.family_may_speak(ctx, umo=U_GROUP, user_id=AMU, exclude=("promise",))[0], "exclude 自己（本插件到点提醒时就这么问）：不问它")
    check(FK.family_may_speak(ctx, umo="napcat:GroupMessage:7002", user_id=AMU)[0], "别的群：照常")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(HOLD_SLEEP)
    n = FK.family_heard(ctx, U_GROUP, "收工 我先去睡了", by="alive", kind="closing")
    check(n == 1 and p.holds.live(G1, DAY + 1), "family_heard：走本插件的 fishkit_heard（马上记上它说的「我先去睡了」）", (n, p.holds.d["holds"]))
    await drain(p)
    check(len(ctx.prompts) == 1 and not p.holds.live(G1, DAY + 1)[0].get("provisional"), "后台抽了一次、确认了")
    check(FK.family_heard(ctx, U_GROUP, "收工 我先去睡了", exclude=("promise",)) == 0, "exclude 自己：不报给它")

    print("\n[7 接口的样子：同步方法、只认 umo（兄弟插件按这个调）]")
    import inspect

    for name in ("away", "fishkit_status", "heard", "fishkit_heard"):
        fn = getattr(M.FatfishPromise, name, None)
        check(callable(fn) and not inspect.iscoroutinefunction(fn), f"{name} 是同步方法")
    check(list(inspect.signature(M.FatfishPromise.away).parameters) == ["self", "umo"]
          and list(inspect.signature(M.FatfishPromise.heard).parameters) == ["self", "umo", "text"]
          and list(inspect.signature(M.FatfishPromise.fishkit_heard).parameters) == ["self", "umo", "text", "by", "kind"],
          "参数：away(umo)、fishkit_status(umo)、heard(umo, text)、fishkit_heard(umo, text, by='', kind='')")
    warn = [x for x in LOGS if x.startswith("WARN")]
    check(not warn, "整个过程没有出错的日志", warn[:5])


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
