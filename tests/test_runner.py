#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""到点去做的那一下（modules/runner.py）单测：不装 AstrBot 也能跑 —— 用一个假的 astrbot.api.logger、假的宿主和假的 QQ 桥，
把插件的钟一秒一秒往前拨，数它叫了几次模型、发了几次、打了几行日志：python tests/test_runner.py [插件目录 默认上一层]
  - 发不出去（QQ 拒收）一整个宽限：模型只叫 1 次（写好的那句存着，重试只重发），试的次数越隔越久，日志不刷屏，最后记成没做成
  - QQ 一直没连上：模型一次都不叫
  - 先没连上、后来连上：补发，发的是第一次写好的那句
  - 不是好友（私聊）/ 被禁言（群里）/ 发送时 QQ 明确拒了：直接记成没做成，不再试，不叫模型
  - 群里答应、要私聊发、他不是好友：退回群里 @ 他
  - 禁言在宽限内解：到点再发一次，中间不试
  - 抽取的回答看不懂：带上截短的原回答再问一次（算名额）；还看不懂 → 记一条「没记上」（cat=unparsable）
  - 到点那句今天的名额用完了：「模型叫不通时发系统提示」开着 → 发系统提示；关着 → 算没发出去、宽限内再试（不叫模型）
  - （11-27 第 4 批 promise-22）会话里关了本插件 / 会话被拉黑 / 4.29.4 会话管理里停用 → 不叫模型、不发，记成没做成（原因写人话）；
    读不到当允许；私聊那个会话关了 → 退回群里 @ 他；兄弟插件（假的群管说了算）说现在不行 → 宽限内改期再试、过了宽限记成没做成
    （这几项用真的 modules/bridge.py + 假的 AstrBot context，fishkit 的 session_allows / family_may_speak 真跑一遍）
  - （第 5 批 promise-16 / 03）到点那句带上这个对话最近的聊天（contexts）、用这个对话的人格；没聊天记录 / 读不了 → 不传 contexts
    （老的假 Bridge.llm 只有 4 个参数，1～7 节照旧过）
  - （promise-C7）预览到点那句：跟到点一样先查（没连上 / 明确发不了 / 会话里关了 → 不叫模型、不花名额），过了才写 ——
    不发、不改 due / tries、不存 draft、不记做了；算名额（预览 + 到点那句的总数）；连点两下只叫一次模型；正在发的不预览
"""

import asyncio
import importlib
import json
import re
import sys
import time
import types
from datetime import datetime
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
LOGS = []


class _Logger:
    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append(str(m))

    def debug(self, m):
        pass


# 假的 astrbot：runner 只用到 astrbot.api.logger
_ab = types.ModuleType("astrbot")
_api = types.ModuleType("astrbot.api")
_api.logger = _Logger()
_ab.api = _api
sys.modules["astrbot"] = _ab
sys.modules["astrbot.api"] = _api
sys.path.insert(0, str(d.parent))
R = importlib.import_module(f"{d.name}.modules.runner")
F = importlib.import_module(f"{d.name}.core.failure")
T = importlib.import_module(f"{d.name}.core.table")
Hd = importlib.import_module(f"{d.name}.core.hold")
ck = importlib.import_module(f"{d.name}.core.clock")
SP = importlib.import_module(f"{d.name}.core.spend")
FK = importlib.import_module(f"{d.name}.fishkit")

RES = []
BJ = ck.BEIJING
G1 = "napcat:GroupMessage:7001"
P1 = "napcat:FriendMessage:10001"
AMU = "10001"
NOW = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


class Bridge:
    def __init__(self):
        self.llm_calls = 0
        self.sends = []  # (umo, 话, @谁)
        self.connected_v = True
        self.pre = {}  # "private" / "group" → (原因, 明确发不了, 禁言到几点)
        self.send_result = (True, "", False)

    def is_ai(self, uid):
        return False

    def connected(self, umo):
        return self.connected_v

    async def precheck(self, kind, umo, uid=None):
        return self.pre.get(kind, ("", False, 0.0))

    async def llm_allowed(self, umo):
        return True

    async def provider_id(self, conf, umo):
        return "fake"

    async def persona(self, umo):
        return ""

    async def llm(self, pid, system, prompt, timeout=30):
        self.llm_calls += 1
        return f"到点啦（第{self.llm_calls}次写的）"

    async def send(self, umo, text, at=None):
        self.sends.append((umo, text, at))
        r = self.send_result(umo) if callable(self.send_result) else self.send_result
        return r

    async def remember(self, umo, hint, line):
        pass


class Store:
    def __init__(self):
        self.events = []

    def event(self, kind, text, now=None):
        self.events.append((kind, text))


class Host:
    def __init__(self, grace=60):
        self.t = NOW
        self.tz, self.tz_label = BJ, "北京时间"
        self.table = T.Table({}, BJ, {"grace_min": grace})
        self.holds = Hd.Holds({}, BJ)
        self.bridge = Bridge()
        self.store = Store()

    def now(self):
        return self.t

    def c(self, group, key, default):
        return default

    def on(self):
        return True

    def tasks_on(self):
        return True

    def promise_on(self):
        return True

    def fallback_on(self):
        return True

    def reload_conf(self):
        pass

    def save(self, force=False):
        pass

    def tick_sec(self):
        return 20.0


def task(h, conv=G1, scene="group", via="at", what="提醒他关火", due=None):
    t, _ = h.table.add_task(conv, conv, scene, AMU, "阿木", what, due or NOW + 60, via=via, now=NOW)
    return t


def run_until(h, r, t, end, step=5.0):
    """插件的钟从现在往前拨到 end，每 step 秒跑一圈（跟后台每 20 秒一圈一样，只是更密）"""
    while h.t <= end and t["status"] == "pending":
        asyncio.run(r.round())
        h.t += step


print("[1 QQ 一直拒收（不是明确发不了）：一整个宽限]")
h = Host()
r = R.Runner(h)
t = task(h)
h.bridge.send_result = (False, F.REFUSED, False)
LOGS.clear()
run_until(h, r, t, NOW + 60 + 2 * 3600)
check(t["status"] == "missed" and t["apology"] == "owed", "过了宽限：记成没做成、欠一个道歉")
check(h.bridge.llm_calls == 1, f"回退检查：模型只叫了 {h.bridge.llm_calls} 次（写好的那句存着，重试只重发；以前每次重试都重写）")
check(len(h.bridge.sends) <= 9, f"回退检查：一小时里只试发了 {len(h.bridge.sends)} 次（1、2、5、10 分钟……越隔越久；以前每分钟一次）")
check(len({x[1] for x in h.bridge.sends}) == 1, "每次重发的都是第一次写好的那句")
lines = [x for x in LOGS if f"#{t['n']}" in x]
check(len(lines) <= 4, f"回退检查：这件事的日志只有 {len(lines)} 行（同一个原因 10 分钟一行；以前每次两行）", lines)

print("\n[2 QQ 一直没连上]")
h = Host()
r = R.Runner(h)
t = task(h)
h.bridge.connected_v = False
run_until(h, r, t, NOW + 60 + 2 * 3600)
check(t["status"] == "missed" and h.bridge.llm_calls == 0 and not h.bridge.sends, "回退检查：连不上就不叫模型、不发；过了宽限记成没做成", (h.bridge.llm_calls, len(h.bridge.sends)))
check(t["apo_why"] == F.OFFLINE and t["tries"] <= 12, f"原因写的是 QQ 没连上；一小时里看了 {t['tries']} 次（先密后疏）")

print("\n[3 开头没连上、后来连上了：补发第一次写好的那句]")
h = Host()
r = R.Runner(h)
t = task(h)
h.bridge.connected_v = False
asyncio.run(r.round())
check(t["status"] == "pending" and t["tries"] == 0, "还没到点：不动")
h.t = NOW + 61
asyncio.run(r.round())
check(t["tries"] == 1 and h.bridge.llm_calls == 0, "到点了没连上：记一次，不叫模型")
h.bridge.connected_v = True
h.bridge.send_result = (False, F.REFUSED, False)
h.t = NOW + 61 + 16
asyncio.run(r.round())
check(h.bridge.llm_calls == 1 and len(h.bridge.sends) == 1, "15 秒后连上了：写一次、发一次（QQ 拒了）")
h.bridge.send_result = (True, "", False)
h.t += 60
asyncio.run(r.round())
check(t["status"] == "pending" and len(h.bridge.sends) == 1, "没到下一次（第二次没成 → 隔 2 分钟）：不试")
h.t += 70
asyncio.run(r.round())
check(t["status"] == "done" and h.bridge.sends[-1][1] == "到点啦（第1次写的）" and h.bridge.llm_calls == 1, "补发成了：发的是第一次写好的那句，模型还是只叫了 1 次", h.bridge.sends)

print("\n[4 明确发不了：不再试]")
h = Host()
r = R.Runner(h)
t = task(h, conv=P1, scene="private", via="private")
h.bridge.pre = {"private": (F.NOT_FRIEND, True, 0.0)}
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "missed" and h.bridge.llm_calls == 0 and not h.bridge.sends and "好友" in t["apo_why"],
      "回退检查：私聊里的、他不是好友 → 直接记成没做成（不叫模型、不发、不再试）")
h = Host()
r = R.Runner(h)
t = task(h)
h.bridge.pre = {"group": (F.MUTED, True, time.time() + 5 * 3600)}
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "missed" and not h.bridge.sends and "禁言" in t["apo_why"], "回退检查：群里被禁言、宽限内解不了 → 直接记成没做成")
h = Host()
r = R.Runner(h)
t = task(h)
h.bridge.send_result = (False, F.NOT_IN_GROUP, True)
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "missed" and len(h.bridge.sends) == 1, "发的时候 QQ 明确拒了（机器人不在群里）→ 记成没做成，不再试")

print("\n[5 群里答应、要私聊发、他不是好友 → 退回群里 @ 他]")
h = Host()
r = R.Runner(h)
t = task(h, via="private")
h.bridge.pre = {"private": (F.NOT_FRIEND, True, 0.0)}
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "done" and h.bridge.sends == [(G1, "到点啦（第1次写的）", AMU)], "私聊那条路不走，改在原来的群里 @ 他", h.bridge.sends)

print("\n[6 禁言在宽限内解：到点再发一次，中间不试]")
h = Host()
r = R.Runner(h)
t = task(h)
h.bridge.pre = {"group": (F.MUTED, True, time.time() + 600)}
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "pending" and t["tries"] == 1 and abs(t["next_try"] - (NOW + 61 + 605)) < 3, "知道 10 分钟后解禁：排到解禁以后", t.get("next_try"))
for _ in range(10):
    h.t += 55
    asyncio.run(r.round())
check(t["status"] == "pending" and not h.bridge.sends and h.bridge.llm_calls == 0, "解禁之前一次都不试、不叫模型")
h.bridge.pre = {}
h.t = NOW + 61 + 610
asyncio.run(r.round())
check(t["status"] == "done" and len(h.bridge.sends) == 1, "解禁以后：发了一次")

print("\n[7 写的时候他改了时间：这次不发，上次写的作废]")
h = Host()
r = R.Runner(h)
t = task(h)
orig = h.bridge.llm


async def edit_while_writing(pid, system, prompt, timeout=30):
    out = await orig(pid, system, prompt, timeout)
    h.table.edit(t, due=NOW + 3 * 3600, now=h.t)
    return out


h.bridge.llm = edit_while_writing
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "pending" and not h.bridge.sends and T.Table.draft(t) is None, "改过时间：旧的那句不发、不存成待发的")


class Store2(Store):
    """会收 cat / uk / ck 这几个字段的假存档"""

    def __init__(self):
        super().__init__()
        self.extra = []

    def event(self, kind, text, now=None, **extra):
        self.events.append((kind, text))
        self.extra.append(dict(extra, kind=kind))


class BudgetHost(Host):
    """带名额的假宿主：真的 fishkit 账本（只在内存里）+ core/spend.py；配置从 conf 读"""

    def __init__(self, conf=None, **kw):
        super().__init__(**kw)
        self.conf = conf or {}
        self.store = Store2()
        self.ledger = FK.CostLedger(None)
        self.spend = SP.Spend(self.ledger, {}, log=LOGS.append, day=self.ledger.day)

    def c(self, group, key, default):
        return self.conf.get(group, {}).get(key, default)

    def fallback_on(self):
        return self.c("tasks", "fallback", True)


def heard(h, bot="好 明早8点提醒你交作业"):
    return {"conv": G1, "umo": G1, "scene": "group", "uid": AMU, "name": "阿木", "admin": False, "ai": False,
            "bot": bot, "user": "明早8点提醒我交作业", "now": h.t, "mine": []}


print("\n[8 抽取的回答看不懂：再问一次（算名额），还看不懂才不记]")
h = BudgetHost({"extract": {"provider_id": "cheap"}})
r = R.Runner(h)
asked = []


def answers(*xs):
    it = iter(xs)

    async def llm(pid, system, prompt, timeout=30):
        asked.append(prompt)
        return next(it)

    return llm


GOOD = '{"items": [{"type": "task", "what": "提醒他交作业", "when": "明早8点", "repeat": "", "via": "", "quote": "明早8点提醒你交作业"}]}'
h.bridge.llm = answers("嗯……我觉得这句里没什么要记的", GOOD)
asyncio.run(r.extract(heard(h)))
check(len(asked) == 2 and "看不懂：缺 items" in asked[1] and "我觉得这句里没什么要记的" in asked[1] and asked[1].startswith(asked[0]),
      "回退检查：回答看不懂 → 带上截短的原回答和「看不懂：缺 items」再问一次（以前直接丢掉这句）", asked[-1:])
check([x["what"] for x in h.table.pending()] == ["提醒他交作业"] and not [e for e in h.store.extra if e["kind"] == "reject"],
      "第二次看懂了：照记，不记「没记上」")
check(h.ledger.used("extract", now=h.t) == 2, f"再问的那一次也算抽取的名额（今天 {h.ledger.used('extract', now=h.t)} 次）")
asked.clear()
h.bridge.llm = answers("随便说说" * 200, "还是随便说说")
asyncio.run(r.extract(heard(h, "好 等会帮你查一下")))
rej = [e for e in h.store.extra if e["kind"] == "reject"]
check(len(asked) == 2 and len(asked[1]) < len(asked[0]) + 400, "第一次的回答很长：再问时只带截短的", len(asked[1]) - len(asked[0]))
check(rej and rej[-1]["cat"] == "unparsable" and rej[-1]["uk"].startswith("u:") and rej[-1]["ck"].startswith("c:") and not re.search(r"\d", rej[-1]["uk"] + rej[-1]["ck"]),
      "两次都看不懂：不记，记一条「没记上」（cat=unparsable，带打码的人键 / 对话键）", rej[-1:])
check(not any(AMU in x or "7001" in x or "阿木" in x for x in h.store.events[-1]), "那条事件的字里没有原号、没有名字", h.store.events[-1:])
h.bridge.llm = answers("看不懂的", "又一句看不懂的")
h.conf["extract"]["daily_max"] = h.ledger.used("extract", now=h.t) + 1
asked.clear()
asyncio.run(r.extract(heard(h)))
check(len(asked) == 1 and h.store.extra[-1]["cat"] == "quota", "名额只剩一次：看不懂也不再问（再问也要名额），记成到上限", h.store.extra[-1:])

print("\n[9 到点那句：今天的名额用完了]")
for fb in (True, False):
    h = BudgetHost({"tasks": {"speak_daily_max": 1, "fallback": fb}})
    r = R.Runner(h)
    r.gap = T.Gap(0)
    t1 = task(h, what="提醒他关火")
    t2 = task(h, what="提醒他收衣服", due=NOW + 900)  # 跟第一件隔 10 分钟以上（不然算同一件）
    h.t = NOW + 910
    asyncio.run(r.round())
    check(t1["status"] == "done" and h.bridge.llm_calls == 1 and h.bridge.sends[0][1] == "到点啦（第1次写的）", f"（fallback {'开' if fb else '关'}）第一件：模型写了（用掉今天唯一的名额）")
    if fb:
        check(t2["status"] == "done" and len(h.bridge.sends) == 2 and "系统提示" in h.bridge.sends[1][1] and h.bridge.llm_calls == 1,
              "第二件：名额用完了 → 不叫模型，发系统提示（「模型叫不通时发一句系统提示」开着）", h.bridge.sends)
    else:
        check(t2["status"] == "pending" and t2["tries"] == 1 and len(h.bridge.sends) == 1 and h.bridge.llm_calls == 1 and "上限" in t2["why"],
              "第二件：名额用完了、系统提示关着 → 算没发出去，宽限内再试（不叫模型）", (t2.get("why"), h.bridge.sends))
        run_until(h, r, t2, NOW + 910 + 2 * 3600)
        check(t2["status"] == "missed" and h.bridge.llm_calls == 1 and len(h.bridge.sends) == 1 and "上限" in t2["apo_why"],
              "一直没名额：过了宽限记成没做成（欠一个道歉，原因写着到上限），一直没再叫模型", (t2["status"], t2.get("apo_why")))
check(sum("提醒时说的那句话今天已经调了" in x for x in LOGS) == 2, "名额用完的日志：每天一行（两个宿主各一行；关着的那个重试了好几次也只一行）",
      [x for x in LOGS if "到点那句" in x])
h = BudgetHost({})  # （11-27 复查 9）到点那句的模型留空（用这个对话正在用的模型）、上限没改过：按 100 算
r = R.Runner(h)
for _ in range(100):
    h.spend.take("speak", 100, now=h.t, pool=R.SPEAK_POOL)
    h.spend.done("speak", True, now=h.t)
t9 = task(h, what="提醒他关火")
h.t = NOW + 61
asyncio.run(r.round())
check(r.speak_daily() == 100 and h.bridge.llm_calls == 0 and t9["status"] == "done" and "系统提示" in h.bridge.sends[-1][1]
      and any("没改过的上限按 100 算" in x for x in LOGS),
      "到点那句的模型留空、上限没改过：今天叫了 100 次就不再叫模型（改发系统提示），原因写着「没改过的上限按 100 算」",
      (r.speak_daily(), h.bridge.llm_calls, [x for x in LOGS if "100" in x][-1:]))

print("\n[10 老的假存档不认 cat / uk / ck：照样记下字]")
h = Host()
r = R.Runner(h)
r._event("reject", "这句没认", h.t, cat="quota", uk="u:x", ck="c:y")
check(h.store.events[-1] == ("reject", "这句没认"), "宿主的存档是老样子（event 只收三个参数）：不报错，只记字")


# ───────── 11-27 第 4 批：真的 Bridge（modules/bridge.py）+ 假的 AstrBot context ─────────
class Plain:
    def __init__(self, text=""):
        self.text = text


class At:
    def __init__(self, qq=""):
        self.qq = qq


class MessageChain:
    def __init__(self, chain=None):
        self.chain = list(chain or [])


_mc = types.ModuleType("astrbot.api.message_components")
_mc.Plain, _mc.At = Plain, At
_evm = types.ModuleType("astrbot.api.event")
_evm.MessageChain = MessageChain
_api.message_components, _api.event = _mc, _evm
sys.modules["astrbot.api.message_components"] = _mc
sys.modules["astrbot.api.event"] = _evm
B = importlib.import_module(f"{d.name}.modules.bridge")
GA_NAME = "astrbot_plugin_fatfish_groupadmin"


class SCtx:
    """假的 AstrBot context：get_config(umo) = 这个会话生效的配置（4.30 的会话覆盖）；get_registered_star = 兄弟插件；
    叫模型、发消息都记下来；没有平台实例（发之前看 QQ 连没连上 → 看不出来 → 当连着）"""

    def __init__(self, cfg=None, peers=None, boom=False):
        self.cfg, self.peers, self.boom = cfg or {}, peers or {}, boom
        self.llm_calls, self.sent = 0, []

    def get_config(self, umo=None):
        if self.boom:
            raise RuntimeError("配置读不到")
        return self.cfg.get(umo, {})

    def get_registered_star(self, name):
        return self.peers.get(name)

    def get_platform_inst(self, pid):
        return None

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.llm_calls += 1
        return types.SimpleNamespace(completion_text="到点啦，该关火了", role="assistant")

    async def send_message(self, umo, chain):
        text = "".join(c.text for c in chain.chain if isinstance(c, Plain))
        self.sent.append((umo, text, next((c.qq for c in chain.chain if isinstance(c, At)), None)))
        return True


class RealHost(Host):
    def __init__(self, ctx, grace=60):
        super().__init__(grace)
        self.context = ctx
        self.bridge = B.Bridge(self)


class FakeSP:
    """4.29.4 的 sp（SharedPreferences）：会话管理写的 session_service_config / session_plugin_config。data：{(umo, key): 值}"""

    def __init__(self, data):
        self.data = data

    async def get_async(self, scope, scope_id, key, default=None):
        return self.data.get((scope_id, key), default)


class GA:
    """假的群管说了算：may_speak 依次给 verdicts 里的答复（最后一个一直给下去）"""

    def __init__(self, *verdicts):
        self.verdicts, self.asked = list(verdicts), []

    def may_speak(self, group_id, user_id="", addressed=False, platform_id="", admin=False):
        self.asked.append((str(group_id), str(user_id), addressed))
        return self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]


def star(obj):
    return types.SimpleNamespace(activated=True, star_cls=obj)


def fire_once(ctx, **kw):
    h = RealHost(ctx)
    r = R.Runner(h)
    t = task(h, **kw)
    h.t = NOW + 61
    asyncio.run(r.round())
    return h, r, t


print("\n[11 会话开关（promise-22）：会话里关了本插件 / 会话被停用了 → 不叫模型、不发，记成没做成]")
OFF = (
    ("这个会话里关了本插件（4.30 会话覆盖 disabled_plugins）", {G1: {"disabled_plugins": [B.SELF]}}, "这个会话里插件被关了"),
    ("这个会话被拉黑了（platform_settings.id_blacklist）", {G1: {"platform_settings": {"id_blacklist": [G1]}}}, "这个会话被停用了"),
    ("这个会话的配置档案没启用本插件（plugin_set）", {G1: {"plugin_set": ["astrbot_plugin_other"]}}, "这个会话里插件被关了"),
)
for label, cfg, want in OFF:
    ctx = SCtx(cfg)
    h, r, t = fire_once(ctx)
    check(t["status"] == "missed" and t["apology"] == "owed" and t["apo_why"] == want and ctx.llm_calls == 0 and not ctx.sent,
          f"回退检查：{label} → 不叫模型、不发，记成没做成（原因：{want}）（老的：到点照发，4.29 上还会冒一句系统提示）",
          (t["status"], t.get("apo_why"), ctx.llm_calls, ctx.sent))
check(any(k == "missed" and "这个会话里发不了" in x and want in x for k, x in h.store.events), "「最近发生的」记了一条（写着原因）", h.store.events)
for label, data, want in (
    ("4.29.4：会话管理里停用了这个会话（sp 的 session_service_config）", {(G1, "session_service_config"): {"session_enabled": False}}, "这个会话被停用了"),
    ("4.29.4：会话管理里在这个会话关了本插件（sp 的 session_plugin_config）", {(G1, "session_plugin_config"): {G1: {"disabled_plugins": [B.SELF]}}},
     "这个会话里插件被关了"),
):
    _api.sp = FakeSP(data)
    try:
        ctx = SCtx()
        h, r, t = fire_once(ctx)
        check(t["status"] == "missed" and t["apo_why"] == want and ctx.llm_calls == 0 and not ctx.sent,
              f"回退检查：{label} → 不叫模型、不发，记成没做成（{want}）（老的：只是不叫模型写，照发系统提示）", (t["status"], t.get("apo_why"), ctx.sent))
    finally:
        del _api.sp
ctx = SCtx(boom=True)
h, r, t = fire_once(ctx)
check(t["status"] == "done" and ctx.llm_calls == 1 and ctx.sent == [(G1, "到点啦，该关火了", AMU)], "会话配置读不到：当允许，照常写、照常发（只有明确关了才不发）",
      (t["status"], ctx.sent))
ctx = SCtx({G1: {"provider_settings": {"enable": False}}})
h, r, t = fire_once(ctx)
check(t["status"] == "done" and ctx.llm_calls == 0 and len(ctx.sent) == 1 and "系统提示" in ctx.sent[0][1],
      "这个会话只是关了 AI：照旧不叫模型写，发系统提示（老规矩不变；4.30 上也读得到了）", ctx.sent)
ctx = SCtx({"napcat:FriendMessage:10001": {"disabled_plugins": [B.SELF]}})
h, r, t = fire_once(ctx, via="private")
check(t["status"] == "done" and ctx.sent == [(G1, "到点啦，该关火了", AMU)], "要私聊发、他那个私聊会话里关了本插件、群里没关：私聊那条路不走，回原来的群 @ 他", ctx.sent)
ctx = SCtx({G1: {"disabled_plugins": [B.SELF]}})
h = RealHost(ctx)
r = R.Runner(h)
rec, _ = h.holds.declare(G1, G1, "group", "sleep", "我去睡了", 10, now=NOW)
h.t = NOW + 11 * 60
asyncio.run(r.round())
check(not h.holds.live(G1, h.t) and (h.holds.d.get("hist") or [{}])[-1].get("how") == "time", "会话里关了本插件：约束到点照样结束（tick 照常）")

print("\n[12 兄弟插件（统一做法一.6）：群管说了算说现在不行 → 宽限内改期再试，过了宽限记成没做成]")
ga = GA((False, "群管让它安静着"), (False, "群管让它安静着"), (True, ""))
ctx = SCtx(peers={GA_NAME: star(ga)})
h, r, t = fire_once(ctx)
check(t["status"] == "pending" and t["tries"] == 1 and "安静" in t["why"] and ctx.llm_calls == 0 and not ctx.sent
      and ga.asked[0] == ("7001", AMU, False),
      "回退检查：群管说了算说现在不行 → 这次不发、不叫模型，宽限内再试（问的是被提醒的人、addressed=False）（老的：照发）", (t.get("why"), ga.asked, ctx.sent))
run_until(h, r, t, NOW + 61 + 3600)
check(t["status"] == "done" and len(ctx.sent) == 1 and ctx.llm_calls == 1 and len(ga.asked) == 3,
      "群管放开了：下一次再试时照常写、照常发（模型只叫这一次）", (t["status"], ga.asked, ctx.sent))
ga = GA((False, "群管让它静音着"))
ctx = SCtx(peers={GA_NAME: star(ga)})
h = RealHost(ctx)
r = R.Runner(h)
t = task(h)
run_until(h, r, t, NOW + 60 + 2 * 3600)
check(t["status"] == "missed" and t["apology"] == "owed" and "静音" in t["apo_why"] and ctx.llm_calls == 0 and not ctx.sent,
      "群管一直不让说：过了宽限记成没做成（欠一个道歉、原因写着），一直没叫模型", (t["status"], t.get("apo_why")))
check(len(ga.asked) <= 12, f"宽限里越隔越久地问（问了 {len(ga.asked)} 次，不是每一圈都问）")


class Alive:
    def quiet_now(self, now=None):
        return {"on": True, "span": "23:00~08:00"}


ctx = SCtx(peers={"astrbot_plugin_fatfish_alive": star(Alive())})
h, r, t = fire_once(ctx)
check(t["status"] == "done" and len(ctx.sent) == 1, "活人感的免打扰时段：用户自己要的提醒不挡（kind=direct）", ctx.sent)


class Boom:
    def may_speak(self, *a, **k):
        raise RuntimeError("x")


ctx = SCtx(peers={GA_NAME: star(Boom())})
h, r, t = fire_once(ctx)
check(t["status"] == "pending" and not ctx.sent and "出错" in t["why"], "群管说了算自己出错：fishkit 从轻（先不说），宽限内再试", t.get("why"))


# ───────── 11-27 第 5 批：到点那句带人格 / 最近的聊天（promise-03 / 16）、预览（promise-C7）─────────
class ChatBridge(Bridge):
    """有 history / persona_info 的假 Bridge（真的 modules/bridge.py 也是这两个方法）；llm 收 contexts"""

    def __init__(self, chat=None):
        super().__init__()
        self.chat = list(chat or [])
        self.got = []  # 每次叫模型收到的 (系统提示, contexts)
        self.hist_asked = []

    async def history(self, umo):
        self.hist_asked.append(umo)
        return [dict(m) for m in self.chat]

    async def persona_info(self, umo):
        return {"id": "猫娘", "prompt": "你是一只猫（编的人格）", "how": "resolve_selected_persona(4.29)"}

    async def llm(self, pid, system, prompt, timeout=30, contexts=None):
        self.got.append((system, contexts))
        return await super().llm(pid, system, prompt, timeout)


print("\n[13 到点那句：带上这个对话最近的聊天（promise-16）、用这个对话的人格（promise-03）]")
CHAT = [{"role": "user", "content": "[11-08 15:00 阿木] 我已经关火了"}, {"role": "assistant", "content": "好的"}]
h = Host()
h.bridge = ChatBridge(CHAT)
r = R.Runner(h)
t = task(h)
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "done" and h.bridge.got and h.bridge.got[-1][1] == CHAT and h.bridge.hist_asked == [G1],
      "回退检查：compose 时带上了最近的聊天（当 contexts；他刚说过「我已经关火了」模型看得到）", h.bridge.got)
check(h.bridge.got[-1][0] == "你是一只猫（编的人格）" and (r.last_speak or {}).get("persona") == "猫娘" and r.last_speak.get("history") == 2,
      "系统提示是这个对话的人格；记下了用的人格和带了几句聊天", r.last_speak)
h = Host()
h.bridge = ChatBridge([])
r = R.Runner(h)
t = task(h)
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "done" and h.bridge.got == [("你是一只猫（编的人格）", None)], "没有聊天记录：不传 contexts", h.bridge.got)


class BadHistory(Bridge):
    async def history(self, umo):
        raise RuntimeError("读不了")


h = Host()
h.bridge = BadHistory()
r = R.Runner(h)
t = task(h)
h.t = NOW + 61
asyncio.run(r.round())
check(t["status"] == "done" and h.bridge.llm_calls == 1, "读聊天出错：不带，照常写、照常发（老的假 Bridge.llm 只有 4 个参数也没事）")

print("\n[14 预览到点那句（promise-C7）：跟到点一样先查，再写 —— 不发、不改、不存 draft、算名额]")


def frozen(t):
    return json.dumps({k: v for k, v in t.items()}, ensure_ascii=False, sort_keys=True)


h = BudgetHost({"tasks": {"speak_daily_max": 5}})
r = R.Runner(h)
t = task(h, what="提醒他关火", due=NOW + 3600)
before = frozen(t)
res = asyncio.run(r.preview(t))
check(res["ok"] and res["text"] == "到点啦（第1次写的）" and res["by"] == "模型写的" and res["way"] == "group" and h.bridge.llm_calls == 1,
      "预览：写出了那句（到点会在群里 @ 他）", res)
check(frozen(t) == before and T.Table.draft(t) is None and t["tries"] == 0 and t["status"] == "pending" and not h.bridge.sends,
      "不发、不改 due / tries、不存 draft、不记做了（这件事一个字段都没动）", (before, frozen(t)))
check(h.ledger.used("preview", now=h.t) == 1 and h.ledger.used("speak", now=h.t) == 0 and r.preview_left() == 4,
      "算名额：记在「预览」名下，也算进到点那句的总数（今天还能预览 min(20-1, 5-1) = 4 次）", (h.ledger.used("preview", now=h.t), r.preview_left()))
check(r.last_speak is None and not [e for e in h.store.extra if e["kind"] == "done"], "预览不算「到点那句用了哪个人格」、不记「做了」")
for _ in range(4):
    asyncio.run(r.preview(t))
res = asyncio.run(r.preview(t))
check(not res["ok"] and "提醒时说的那句话今天已经调了 5 次" in res["why"] and "预览" in res["why"] and h.bridge.llm_calls == 5 and r.preview_left() == 0,
      "预览把到点那句今天的 5 次用完了：第 6 次不叫模型（原因写着含预览）", res["why"])
h.t = NOW + 3605
asyncio.run(r.round())
check(t["status"] == "done" and "系统提示" in h.bridge.sends[-1][1] and h.bridge.llm_calls == 5,
      "预览也算进到点那句的总数：真到点时名额没了 → 发系统提示（不多叫模型）", h.bridge.sends)

h = BudgetHost()
r = R.Runner(h)
t = task(h, due=NOW + 3600)
gate = asyncio.Event()
orig = h.bridge.llm


async def slow_llm(pid, system, prompt, timeout=30):
    await gate.wait()
    return await orig(pid, system, prompt, timeout)


h.bridge.llm = slow_llm


async def two_clicks():
    a = asyncio.ensure_future(r.preview(t))
    await asyncio.sleep(0)
    b = await r.preview(t)
    gate.set()
    return await a, b


first, second = asyncio.run(two_clicks())
check(first["ok"] and second["busy"] and "正在预览" in second["why"] and h.bridge.llm_calls == 1 and h.ledger.used("preview", now=h.t) == 1,
      "同一件事连点两下：只叫一次模型（第二下回「正在预览」，不算名额）", (first, second))
h.bridge.llm = orig
r.firing.add(t["n"])
res = asyncio.run(r.preview(t))
check(res["busy"] and "正在发" in res["why"] and h.bridge.llm_calls == 1, "正在发的那件不预览")
r.firing.discard(t["n"])

for label, setup, want in (
    ("QQ 没连上", lambda b: setattr(b, "connected_v", False), F.OFFLINE),
    ("群里被禁言（明确发不了）", lambda b: b.pre.update({"group": (F.MUTED, True, 0.0)}), F.MUTED),
):
    h = BudgetHost()
    r = R.Runner(h)
    t = task(h, due=NOW + 3600)
    setup(h.bridge)
    LOGS.clear()
    res = asyncio.run(r.preview(t))
    check(not res["ok"] and want in res["why"] and h.bridge.llm_calls == 0 and h.ledger.used("preview", now=h.t) == 0
          and t["tries"] == 0 and not [x for x in LOGS if "没发出去" in x],
          f"{label}：跟到点一样先查 → 不叫模型、不花名额，原因写着（不打「没发出去」的日志、不改 tries）", (res, LOGS[-2:]))
ctx = SCtx({G1: {"disabled_plugins": [B.SELF]}})
h = RealHost(ctx)
r = R.Runner(h)
t = task(h, due=NOW + 3600)
res = asyncio.run(r.preview(t))
check(not res["ok"] and "这个会话里插件被关了" in res["why"] and ctx.llm_calls == 0 and t["status"] == "pending",
      "会话里关了本插件（真 Bridge）：预览说到点会发不出去，不叫模型、不记成没做成", res)
h = BudgetHost()
r = R.Runner(h)
t = task(h, via="private")
h.bridge.pre = {"private": (F.NOT_FRIEND, True, 0.0)}
res = asyncio.run(r.preview(t))
check(res["ok"] and res["way"] == "group" and any("好友" in x for x in res["notes"]), "要私聊发、他不是好友：预览写着私聊发不了、到点会退回群里 @ 他", res)
h = BudgetHost({"tasks": {"speak_daily_max": 0}})
r = R.Runner(h)
t = task(h, due=NOW + 3600)
res = asyncio.run(r.preview(t))
check(not res["ok"] and "填了 0" in res["why"] and h.bridge.llm_calls == 0, "到点那句的上限填了 0：预览也不叫模型", res["why"])
h = BudgetHost()
r = R.Runner(h)
t = task(h)
h.table.cancel(t, "x", NOW)
res = asyncio.run(r.preview(t))
check(not res["ok"] and "还没做的" in res["why"] and h.bridge.llm_calls == 0, "取消了的不能预览")
p, _ = h.table.add_promise(G1, G1, "group", AMU, "阿木", "帮他查天气", now=NOW)
check("还没做的到点的事" in asyncio.run(r.preview(p))["why"], "没说时间的答应不能预览（不会到点去做）")
h = BudgetHost()
r = R.Runner(h)
t = task(h, due=NOW + 3600)
h.holds.declare(G1, G1, "group", "sleep", "我去睡了", 120, now=NOW)
seen = []
orig2 = h.bridge.llm


async def peek(pid, system, prompt, timeout=30):
    seen.append(prompt)
    return await orig2(pid, system, prompt, timeout)


h.bridge.llm = peek
asyncio.run(r.preview(t))
check(seen and re.search(r"现在是 11-08（周.）16:00", seen[0]) and "你这会儿在睡觉" in seen[0],
      "按到点那一刻写（现在是排好的时间；那时候还在睡也照实写）", seen[:1])

# ───────── 11-27 第 7 批：送达稳健（promise-09 风控熔断、promise-10 人退群、promise-23③ 间隔记对地方）─────────
print("\n[15 classify：QQ 风控只认明确的信号（retcode 1200 + EventChecker，或写着「风控」）]")


class ActionFailed(Exception):
    """跟 aiocqhttp 的 ActionFailed 一样的 repr（<ActionFailed status='failed', retcode=…, message=…>）"""

    def __init__(self, **result):
        self.result = result

    def __repr__(self):
        return "<ActionFailed " + ", ".join(f"{k}={v!r}" for k, v in self.result.items()) + ">"


EC = ActionFailed(status="failed", retcode=1200, data=None, message="EventChecker Failed: NTEvent sendMsg EventRet: result: 299", wording="EventChecker Failed")
check(F.classify(EC) == (F.RISK, False) and F.is_risk(EC), "retcode=1200 + EventChecker → 风控（不算明确发不了：交给整号暂停）", F.classify(EC))
check(F.classify(repr(EC).lower()) == (F.RISK, False) and F.classify(repr(EC).upper().replace("RETCODE", "retcode")) == (F.RISK, False),
      "EventChecker 不分大小写")
only1200 = ActionFailed(status="failed", retcode=1200, data=None, message="发送消息失败", wording="")
check(F.classify(only1200) == (F.REFUSED, False) and not F.is_risk(only1200), "回退检查（复核）：只有 1200、没写 EventChecker → 不算风控（NapCat 很多普通失败也用这个码）",
      F.classify(only1200))
check(F.classify(ActionFailed(status="failed", retcode=1400, msg="服务器繁忙")) == (F.REFUSED, False), "1400「服务器繁忙」（e2e M 节那种）→ 照旧是拒收")
check(F.classify(ActionFailed(status="failed", retcode=100, message="账号被风控，暂时无法发送")) == (F.RISK, False), "明确写着「风控」→ 风控")
check(F.classify(ActionFailed(status="failed", retcode=1200, message="EventChecker", wording="x")) == (F.RISK, False)
      and not F.is_risk("retcode=12000 eventchecker") and not F.is_risk("eventchecker"), "1200 要是独立的码（12000 不算）、光有 EventChecker 不算")
for err, want in ((ActionFailed(retcode=100, message="对方不是你的好友"), (F.NOT_FRIEND, True)),
                  (ActionFailed(retcode=100, message="机器人被禁言了"), (F.MUTED, True)),
                  (ActionFailed(retcode=100, message="机器人不在该群"), (F.NOT_IN_GROUP, True)),
                  ("ApiNotAvailable()", (F.OFFLINE, False)), ("TimeoutError()", (F.NO_REPLY, False))):
    check(F.classify(err) == want, f"老的照旧：{want[0]}", F.classify(err))
check(F.member_gone(ActionFailed(retcode=200, message="Error: 群(7001)成员10001不存在")) and F.member_gone("GROUP_MEMBER_NOT_FOUND")
      and F.member_gone("群员不存在") and F.member_gone("user is not a group member"),
      "查群成员：明确说「成员不存在 / 不是群成员」才算他不在")
check(not F.member_gone(ActionFailed(retcode=200, message="群(7001)成员10001获取失败 timeout")) and not F.member_gone("TimeoutError()")
      and not F.member_gone("Uin2Uid Error 10001不存在") and not F.member_gone("群(7001)不存在") and not F.member_gone(""),
      "获取失败 / 超时 / 号解析不了 / 群不存在：都不算（当他还在）")
check(F.fail_cat(F.RISK) == "risk" and F.fail_cat(F.REFUSED) == "refused" and F.fail_cat("别的") == "error", "发送失败的种类：风控单独一类")

print("\n[16 风控熔断（Circuit）：10 分钟里 2 次 → 整号暂停；后面的事不叫模型、改到暂停结束；落盘；手动解除]")
import tempfile  # noqa: E402

ST = importlib.import_module(f"{d.name}.core.store")
RISK_GAP = F.RISK_WINDOW + 1


def risky(umo):
    return (False, F.RISK, False)


h = Host(grace=240)
h.circuit = F.Circuit({}, pause_min=120)
r = R.Runner(h)
r.gap = T.Gap(0)
t1 = task(h, what="提醒他关火")
t2 = task(h, what="提醒他收衣服", due=NOW + 700)  # 跟第一件隔 10 分钟以上（不然算同一件）
t3 = task(h, what="提醒他喝水", due=NOW + 5400)
h.bridge.send_result = risky
h.t = NOW + 61
asyncio.run(r.round())
check(t1["status"] == "pending" and t1["tries"] == 1 and h.circuit.until("napcat", h.t) == 0 and len(h.bridge.sends) == 1 and t1["why"] == F.RISK,
      "第一次被风控拦：这件照常越隔越久地重试（1 分钟后），还没暂停", (t1.get("why"), h.circuit.view(h.t)))
h.t = NOW + 125
asyncio.run(r.round())
cu = h.circuit.until("napcat", h.t)
check(cu and abs(cu - (NOW + 125 + 7200)) < 30 and len(h.bridge.sends) == 2,
      "10 分钟里第二次被拦 → 整个号暂停 120 分钟（配置的时长）", h.circuit.view(h.t))
check(t1["next_try"] == cu and t1["status"] == "pending" and h.bridge.llm_calls == 1, "被拦的那件改到暂停结束再试（宽限 4 小时内）；那句只写了一次",
      (t1.get("next_try"), cu))
check(any(k == "risk" and "暂停到" in x for k, x in h.store.events), "「最近发生的」记了一条风控暂停", h.store.events[-3:])
h.bridge.send_result = (True, "", False)
for when_ in (NOW + 701, NOW + 5401):
    h.t = when_
    asyncio.run(r.round())
check(h.bridge.llm_calls == 1 and len(h.bridge.sends) == 2 and t2["next_try"] == cu and t3["next_try"] == cu and t2["why"] == t3["why"] == F.RISK_HOLD
      and t2["status"] == t3["status"] == "pending",
      "回退检查：暂停期间新到点的两件 → 不叫模型、不发、不去查，改期到暂停结束（以前各自往风控上撞）", (h.bridge.llm_calls, t2.get("why"), t3.get("why")))
check(h.circuit.fails(1, h.t).get("risk") == 2, "发送失败按种类记了数（风控 2 次）", h.circuit.fails(1, h.t))
pv0 = asyncio.run(r.preview(t3))
check(not pv0["ok"] and "风控" in pv0["why"] and h.bridge.llm_calls == 1, "预览也一样：暂停着不叫模型", pv0)
h.t = cu + 5
asyncio.run(r.round())
check(t1["status"] == t2["status"] == t3["status"] == "done" and h.circuit.until("napcat", h.t) == 0 and h.bridge.llm_calls == 3,
      "暂停到点：三件都补上了（自己恢复；第一件发的是写好的那句）", (t1["status"], t2["status"], t3["status"]))

h = Host(grace=60)
h.circuit = F.Circuit({}, pause_min=120)
r = R.Runner(h)
r.gap = T.Gap(0)
a1 = task(h, what="提醒他关火")
a2 = task(h, what="提醒他收衣服", due=NOW + 700)
h.bridge.send_result = risky
for when_ in (NOW + 61, NOW + 125, NOW + 701):
    h.t = when_
    asyncio.run(r.round())
check(a1["status"] == "missed" and a1["apology"] == "owed" and a1["apo_why"] == F.RISK and a2["status"] == "missed" and a2["apo_why"] == F.RISK_HOLD,
      "暂停 2 小时、宽限只有 1 小时：过了宽限按没做成、欠一个道歉（不硬撑着到点再发）", (a1["status"], a1.get("apo_why"), a2["status"], a2.get("apo_why")))

h = Host()
h.circuit = F.Circuit({}, pause_min=120)
r = R.Runner(h)
r.gap = T.Gap(0)
b1 = task(h, what="提醒他关火")
h.bridge.send_result = (False, F.REFUSED, False)  # 1400 服务器繁忙那种
run_until(h, r, b1, NOW + 60 + 2 * 3600)
check(b1["status"] == "missed" and not h.circuit.view(h.t) and len(h.bridge.sends) <= 9, "回退检查：普通的拒收（1400）照旧越隔越久地重试、不熔断",
      (b1["status"], h.circuit.view(h.t), len(h.bridge.sends)))

with tempfile.TemporaryDirectory() as td:
    st = ST.Store(Path(td) / "promise.json")
    c1 = F.Circuit(st.data["stats"], pause_min=120, mark=st.mark)
    c1.hit("napcat", NOW)
    u1 = c1.hit("napcat", NOW + 300)
    st.save(force=True)
    st2 = ST.Store(Path(td) / "promise.json")
    c2 = F.Circuit(st2.data["stats"], pause_min=120, mark=st2.mark)
    check(u1 and c2.until("napcat", NOW + 600) == u1 and c2.view(NOW + 600)[0]["platform"] == "napcat",
          "暂停状态在存档的 stats 里：重新读存档还在（重启以后接着暂停）", c2.view(NOW + 600))
    check(c2.until("aiocqhttp", NOW + 600) == 0, "按平台实例分开：别的号不受影响")
    check(c2.clear(now=NOW + 700) == ["napcat"] and c2.until("napcat", NOW + 700) == 0 and st2.dirty, "手动解除：马上恢复（存档记着脏，下次写盘）")
    check(c2.hit("napcat", NOW + 800) == 0 and c2.hit("napcat", NOW + 800 + RISK_GAP) == 0 and c2.hit("napcat", NOW + 800 + RISK_GAP + 60),
          "解除以后重新数：隔了 10 分钟以上的两次不算，10 分钟里两次又暂停")
c0 = F.Circuit({}, pause_min=0)
check(c0.hit("napcat", NOW) == 0 and c0.hit("napcat", NOW + 10) == 0 and c0.until("napcat", NOW + 20) == 0, "暂停时长填 0：不暂停（只记数）")
c3 = F.Circuit({}, pause_min=120)
c3.hit("napcat", NOW)
c3.ok("napcat", NOW + 30)
check(c3.hit("napcat", NOW + 60) == 0, "被拦一次以后又发成了：之前那次不算（号没被整个封住）")
logs_c, warns_c = [], []
c4 = F.Circuit({}, pause_min=120, log=logs_c.append, warn=warns_c.append)
c4.hit("napcat", NOW)
c4.hit("napcat", NOW + 5)
c4.clear(now=NOW + 10)
c4.hit("napcat", NOW + 20)
c4.hit("napcat", NOW + 25)
c4.until("napcat", NOW + 25 + 7201)
check(len(warns_c) == 2 and all("暂停主动发消息 120 分钟" in x for x in warns_c) and len(logs_c) == 2 and "手动解除" in logs_c[0]
      and "到点了" in logs_c[1] and not any(re.search(r"\d{5,}", x) for x in warns_c + logs_c),
      "开始暂停打警告；手动解除 / 到点恢复打一行（都没有号码）", (warns_c, logs_c))

print("\n[17 被提醒的人不在群了（promise-10）：重复的停掉、一次性的没做成]")
h = Host()
r = R.Runner(h)
rep = task(h, what="每天提醒他打卡")
rep["repeat"] = "daily"
h.bridge.pre = {"group": (F.TARGET_LEFT, True, 0.0)}
h.t = NOW + 61
asyncio.run(r.round())
check(rep["status"] == "paused" and rep["pause_why"] == F.TARGET_LEFT and rep["paused_by"] == "插件" and h.bridge.llm_calls == 0 and not h.bridge.sends,
      "回退检查：重复的、他不在这个群了 → 停掉（暂停、写明原因），不叫模型、不发（以前天天 @ 一个退了群的人）", rep)
check(any(k == "stop" and "不在这个群了" in x and "面板里" in x for k, x in h.store.events) and not any(AMU in x for _, x in h.store.events),
      "记了一条事件（面板看得到；没有原号）", h.store.events[-2:])
h = Host()
r = R.Runner(h)
one = task(h, what="提醒他关火")
h.bridge.pre = {"group": (F.TARGET_LEFT, True, 0.0)}
h.t = NOW + 61
asyncio.run(r.round())
check(one["status"] == "missed" and one["apo_why"] == F.TARGET_LEFT and h.bridge.llm_calls == 0, "一次性的 → 没做成（欠一个道歉，原因写着他不在这个群了）", one)
h = Host()
r = R.Runner(h)
pv1 = task(h, what="提醒他关火", via="private")
h.bridge.pre = {"group": (F.TARGET_LEFT, True, 0.0)}
h.t = NOW + 61
asyncio.run(r.round())
check(pv1["status"] == "done" and h.bridge.sends and h.bridge.sends[0][0] == "napcat:FriendMessage:10001", "要私聊发、私聊发得了：照常私聊发（群里那条路不走）", h.bridge.sends)
h = Host()
r = R.Runner(h)
un = task(h, what="每天提醒他打卡")
un["repeat"] = "daily"
h.bridge.pre = {"group": (F.TARGET_UNSURE, True, time.time() + 60)}
h.t = NOW + 61
asyncio.run(r.round())
check(un["status"] == "pending" and un["tries"] == 1 and abs(un["next_try"] - (NOW + 61 + 65)) < 3 and not h.bridge.sends,
      "第一次查到「不是成员」：先不发，一分钟后再查（不急着停）", (un.get("next_try"), un.get("why")))
h.bridge.pre = {"group": (F.TARGET_LEFT, True, 0.0)}
h.t = NOW + 61 + 70
asyncio.run(r.round())
check(un["status"] == "paused" and h.bridge.llm_calls == 0, "再查一次还说不在：停掉")

print("\n[17b 抽取 → 进表（promise-04）：每隔多久 / 一共几次接到表上；群里间隔太短 → 不记、下一轮告诉模型]")
IV = ('{"items": [{"type": "task", "what": "提醒他喝水", "when": "每两小时，一共3次", "repeat": "每2小时", "via": "",'
      ' "quote": "每两小时提醒你喝水，一共3次"}]}')
h = BudgetHost()
r = R.Runner(h)
h.bridge.llm = answers(IV)
xp = dict(heard(h, "好 每两小时提醒你喝水，一共3次"), conv=P1, umo=P1, scene="private", user="每两小时提醒我喝水")
asyncio.run(r.extract(xp))
got = h.table.pending()
check(len(got) == 1 and got[0]["repeat"] == "interval" and got[0]["every"] == 120 and got[0]["left"] == 3,
      "私聊里「每两小时提醒你喝水，一共 3 次」→ 表里记成每 2 小时、一共 3 次", got)
check(any(k == "add" for k, _ in h.store.events), "记了一条「记下」事件")
HALF = '{"items": [{"type": "task", "what": "提醒他喝水", "when": "每半小时", "repeat": "", "via": "", "quote": "每半小时提醒你喝水"}]}'
h = BudgetHost()
r = R.Runner(h)
h.bridge.llm = answers(HALF)
asyncio.run(r.extract(heard(h, "好 每半小时提醒你喝水")))
notes = h.table.d["notes"]
rej = [e for e in h.store.extra if e["kind"] == "reject"]
check(not h.table.pending() and notes and "间隔太短" in notes[-1]["text"] and "群里最少每 60 分钟" in notes[-1]["text"] and rej and rej[-1]["cat"] == "every",
      "群里每半小时：不记；记一条「没记上」给他下次来时的模型看（原因写着群里最少 60 分钟），事件种类 every", (notes[-1:], rej[-1:]))

print("\n[18 私聊发不出去、退回群里 @ 时：20 秒间隔记在群上（promise-23③）]")
h = Host()
r = R.Runner(h)
ta = task(h, what="提醒他关火", via="private")
tb_ = task(h, what="提醒他收衣服", due=NOW + 700)
h.bridge.pre = {"private": (F.NOT_FRIEND, True, 0.0)}
h.t = NOW + 701
asyncio.run(r.round())
check(ta["status"] == "done" and tb_["status"] == "pending" and len(h.bridge.sends) == 1 and h.bridge.sends[0][0] == G1,
      "回退检查：退回群里 @ 了一条 → 同一圈里同一个群的另一件不再紧跟着发（以前只记在私聊那个目的地上，群里连着两条）", h.bridge.sends)
check(G1 in r.gap.last and "napcat:FriendMessage:10001" not in r.gap.last, "间隔记在实际发出去的群上（没记在私聊上）", r.gap.last)
real = time.time
try:
    time.time = lambda: real() + 25
    asyncio.run(r.round())
finally:
    time.time = real
check(tb_["status"] == "done" and len(h.bridge.sends) == 2, "隔够 20 秒：下一圈照常发")
h = Host()
r = R.Runner(h)
tc = task(h, what="提醒他关火", via="private")
r.gap.mark(G1, time.time())
h.bridge.pre = {"private": (F.NOT_FRIEND, True, 0.0)}
h.t = NOW + 61
asyncio.run(r.round())
check(tc["status"] == "pending" and tc["tries"] == 0 and h.bridge.llm_calls == 0 and not h.bridge.sends,
      "要退回的那个群刚发过别的：这一圈不写、不发、不算一次没做成（下一圈再来）", (tc.get("tries"), h.bridge.sends))

print("\n[19 （11-27 复查 3）一圈里几件都到点：做前一件（等模型）的时候后一件被推迟 / 取消 / 暂停 → 后一件照改过的来]")
P2 = "napcat:FriendMessage:20002"


def two_due(h):
    x1, _ = h.table.add_task(P1, P1, "private", AMU, "阿木", "提醒他起床", NOW - 30, now=NOW - 600)
    x2, _ = h.table.add_task(P2, P2, "private", "20002", "小橙", "提醒他吃药", NOW - 20, now=NOW - 600)
    return x1, x2


def first_call_does(h, fn):
    """假模型：第一次被叫（写第一件）的时候顺手动一下表（像面板 / 抽取在这几秒里改了）"""
    seen = []

    async def llm(pid, system, prompt, timeout=30):
        seen.append(prompt)
        if len(seen) == 1:
            fn()
        return f"到点啦（第{len(seen)}次写的）"

    h.bridge.llm = llm
    return seen


h = Host()
r = R.Runner(h)
x1, x2 = two_due(h)
seen = first_call_does(h, lambda: h.table.snooze(x2, 30, h.now(), by="面板"))
asyncio.run(r.round())
check(x1["status"] == "done" and x2["status"] == "pending" and float(x2["due"]) == NOW + 1800 and len(h.bridge.sends) == 1
      and h.bridge.sends[0][0] == P1 and len(seen) == 1,
      "回退检查：写第一件的时候第二件被推迟 30 分钟 → 第二件这一圈不发、推迟留着（复查实测：以前两件都在 15:00 发了、推迟没了）",
      (x2["status"], ck.fmt(x2["due"], BJ), h.bridge.sends))
h.t = NOW + 1801
asyncio.run(r.round())
check(x2["status"] == "done" and len(h.bridge.sends) == 2 and h.bridge.sends[1][0] == P2, "到了推迟以后的点：照常发", h.bridge.sends)
h = Host()
r = R.Runner(h)
x1, x2 = two_due(h)
h.table.save_draft(x2, "该吃药啦（上次写好的）", "模型写的")
seen = first_call_does(h, lambda: h.table.cancel(x2, "面板", h.now()))
asyncio.run(r.round())
check(x1["status"] == "done" and x2["status"] == "cancelled" and len(h.bridge.sends) == 1 and "draft" not in x2,
      "回退检查：存着草稿的那件在同一圈里被取消 → 不照着草稿发出去；取消顺手把草稿清掉（以前取消不清草稿、同一圈照样发了）",
      (x2["status"], h.bridge.sends, x2.get("draft")))
h = Host()
r = R.Runner(h)
x1, x2 = two_due(h)
x2["repeat"] = "daily"
seen = first_call_does(h, lambda: h.table.pause(x2, h.now(), by="面板"))
asyncio.run(r.round())
check(x2["status"] == "paused" and len(h.bridge.sends) == 1, "同一圈里被暂停的那件：不发", (x2["status"], h.bridge.sends))
h = Host()
r = R.Runner(h)
x3 = task(h, what="提醒他关火", due=NOW + 60)
h.table.save_draft(x3, "关火啦（上次写好的）", "模型写的")
orig_pre = h.bridge.precheck


async def pre_then_cancel(kind, umo, uid=None):
    h.table.cancel(x3, "阿木", h.now())  # 查能不能发的那一下，他说了「不用提醒了」
    return await orig_pre(kind, umo, uid)


h.bridge.precheck = pre_then_cancel
h.t = NOW + 61
asyncio.run(r.round())
check(x3["status"] == "cancelled" and not h.bridge.sends and h.bridge.llm_calls == 0,
      "草稿那一路（不叫模型、一路发到底）：发之前再看一眼，查的这几秒里取消了 → 不发", (x3["status"], h.bridge.sends))
print("\n[20 （11-27 复查 11）「不记：…」那行日志：原因里抄着的原话片段也打码（换名字、打掉长数字、按日志的长度截短）]")
h = BudgetHost({"extract": {"provider_id": "cheap"}})
r = R.Runner(h)
bad_when = {"type": "task", "what": "提醒他交作业", "when": "阿木说的10001号那天", "repeat": "", "via": "", "quote": "几分钟后提醒你交作业"}
h.bridge.llm = answers(json.dumps({"items": [bad_when]}, ensure_ascii=False))
LOGS.clear()
asyncio.run(r.extract(dict(heard(h, "好 几分钟后提醒你交作业"), user="过会儿提醒我")))
lines = [x for x in LOGS if "不记：" in x]
check(lines and "时间没看懂" in lines[0] and not any("阿木" in x or "10001" in x for x in lines),
      "回退检查：原因「时间没看懂（阿木说的10001号那天）」进日志时名字只留第一个字、长数字换掉（复查：以前原样打出、最多 60 字）", lines)
base_t = {"status": "pending", "kind": "task", "due": NOW, "next_try": 0}
check(R.Runner.still_due(base_t, NOW) and not R.Runner.still_due(dict(base_t, status="paused"), NOW)
      and not R.Runner.still_due(dict(base_t, due=NOW + 60), NOW) and not R.Runner.still_due(dict(base_t, next_try=NOW + 60), NOW)
      and not R.Runner.still_due(dict(base_t, kind="promise"), NOW) and not R.Runner.still_due(dict(base_t, due="乱"), NOW),
      "still_due：只有还没做、到点了、没在等重试的到点的事才算")

ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
