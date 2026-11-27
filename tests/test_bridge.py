#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跟 AstrBot 打交道的那一层（modules/bridge.py）单测：不装 AstrBot 也能跑 —— 照 test_hooks / test_runner 的做法，
给一套假的 astrbot（只有 bridge 用到的那几个名字）、假的 persona_manager / conversation_manager / llm_generate：
python tests/test_bridge.py [插件目录 默认上一层]
  - （promise-03）到点那句用这个对话正在用的人格（persona_info → fishkit.session_persona）：
      4.29 的签名（带 conversation_persona_id）：会话管理设的 > 对话里 /persona 设的 > 配置档案默认；对话人格是 [%None] → 不给人格；
      4.30 的签名（只有 umo、platform_name）：按会话生效的配置；没有 resolve_selected_persona（更老的）→ 配置档案的默认人格；
      resolve 出错 / fishkit 自己出错 → 退回默认人格；什么都拿不到 → 不给人格。记下最近一次的人格和走的哪一路（不带 umo）
  - （promise-16）最近的聊天（history → core/scene.recent_chat）：最多 6 条、合计 600 字、多模态只取文字、工具调用 / system 不要、
    AstrBot 附的 <system_reminder> 只留时间和昵称（不带 QQ 号）、第一条是 user；读不到 → []
  - llm：给了 contexts 才传这个参数（老的 llm_generate 没有它照样能用）
  - 跟 runner 接起来：用任务里存的 umo 查人格和聊天，写那句时系统提示是那个人格、contexts 是最近的聊天；记下用的哪个人格
号码都是编的 5 位以内的数（群 7001，人 10001 / 20002），名字也是编的。
"""

import asyncio
import importlib
import json
import sys
import types
from datetime import datetime
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
LOGS = []


class _Logger:
    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append("WARN " + str(m))

    def debug(self, m):
        LOGS.append("DEBUG " + str(m))


class Plain:
    def __init__(self, text=""):
        self.text = text


class At:
    def __init__(self, qq=""):
        self.qq = qq


class MessageChain:
    def __init__(self, chain=None):
        self.chain = list(chain or [])


# 假的 astrbot：bridge 只用到 logger、MessageChain、Plain / At（别的 astrbot.core.* 拿不到 → 走退路）
_ab = types.ModuleType("astrbot")
_api = types.ModuleType("astrbot.api")
_api.logger = _Logger()
_mc = types.ModuleType("astrbot.api.message_components")
_mc.Plain, _mc.At = Plain, At
_evm = types.ModuleType("astrbot.api.event")
_evm.MessageChain = MessageChain
_api.message_components, _api.event = _mc, _evm
_ab.api = _api
sys.modules.update({"astrbot": _ab, "astrbot.api": _api, "astrbot.api.message_components": _mc, "astrbot.api.event": _evm})
sys.path.insert(0, str(d.parent))
B = importlib.import_module(f"{d.name}.modules.bridge")
R = importlib.import_module(f"{d.name}.modules.runner")
T = importlib.import_module(f"{d.name}.core.table")
Hd = importlib.import_module(f"{d.name}.core.hold")
ck = importlib.import_module(f"{d.name}.core.clock")
SC = importlib.import_module(f"{d.name}.core.scene")

RES = []
BJ = ck.BEIJING
G1 = "napcat:GroupMessage:7001"
U1 = "napcat:GroupMessage:10001_7001"  # 开了会话隔离时记下的那个 umo（跟群不一样）
AMU, XC = "10001", "20002"
NOW = datetime(2026, 11, 27, 7, 50, tzinfo=BJ).timestamp()
PERSONAS = [
    {"name": "default", "prompt": "默认人格（编的）", "_begin_dialogs_processed": [{"role": "user", "content": "开场白"}]},
    {"name": "猫娘", "prompt": "你是一只猫（编的人格）", "_begin_dialogs_processed": [{"role": "user", "content": "喵"}]},
    {"name": "严肃", "prompt": "说话简短（编的人格）"},
]


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:800]}"))


def run(coro):
    return asyncio.run(coro)


# ───────── 假的 AstrBot ─────────
class PM429:
    """4.29.4 的 persona_manager：resolve_selected_persona(*, umo, conversation_persona_id, platform_name, provider_settings=None) → 4 元组。
    顺序照 AstrBot（core/persona_mgr.py:123-205）：会话管理设的 session_service_config.persona_id > 对话的 persona_id（[%None] = 不要）> 默认"""

    def __init__(self, forced=None, default="default", boom=False):
        self.by_name = {p["name"]: p for p in PERSONAS}
        self.forced, self.default, self.boom = dict(forced or {}), default, boom
        self.asked = []

    async def resolve_selected_persona(self, *, umo, conversation_persona_id, platform_name, provider_settings=None):
        self.asked.append(("resolve", umo, conversation_persona_id))
        if self.boom:
            raise RuntimeError("坏了")
        force = self.forced.get(umo)
        pid = force
        if not pid:
            pid = conversation_persona_id
            if pid is None:
                pid = self.default
        return pid, self.by_name.get(pid), force, False

    async def get_default_persona_v3(self, umo=None):
        self.asked.append(("default", umo, None))
        return self.by_name[self.default]


class PM430:
    """4.30 的 persona_manager：resolve_selected_persona(*, umo, platform_name) → 3 元组（人格只看会话生效的配置）"""

    def __init__(self, by_umo=None, default="default"):
        self.by_name = {p["name"]: p for p in PERSONAS}
        self.by_umo, self.default = dict(by_umo or {}), default
        self.asked = []

    async def resolve_selected_persona(self, *, umo, platform_name):
        self.asked.append(("resolve", umo, platform_name))
        pid = self.by_umo.get(umo, self.default)
        return pid, self.by_name.get(pid), False

    async def get_default_persona_v3(self, umo=None):
        self.asked.append(("default", umo, None))
        return self.by_name[self.default]


class PMOld:
    """更老的：只有 get_default_persona_v3"""

    def __init__(self):
        self.asked = []

    async def get_default_persona_v3(self, umo=None):
        self.asked.append(("default", umo, None))
        return {"name": "default", "prompt": "默认人格（编的）"}


class Conv:
    def __init__(self, persona_id=None, history=None):
        self.persona_id = persona_id
        self.history = history if isinstance(history, str) else json.dumps(history or [], ensure_ascii=False)


class CM:
    """两版都有的 conversation_manager：get_curr_conversation_id(umo) / get_conversation(umo, cid)（history 是 JSON 字串）"""

    def __init__(self, convs=None, boom=False):
        self.convs = dict(convs or {})  # umo → Conv
        self.boom = boom
        self.asked = []

    async def get_curr_conversation_id(self, umo):
        self.asked.append(umo)
        return f"cid-{len(umo)}" if umo in self.convs else None

    async def get_conversation(self, umo, cid, create_if_not_exists=False):
        if self.boom:
            raise RuntimeError("数据库坏了")
        return self.convs.get(umo)


class Ctx:
    def __init__(self, pm=None, cm=None, old_llm=False):
        if pm is not None:
            self.persona_manager = pm
        if cm is not None:
            self.conversation_manager = cm
        self.calls = []  # llm_generate 收到的参数
        self.sent = []
        if old_llm:
            self.llm_generate = self._old_llm

    def get_config(self, umo=None):
        return {}

    def get_platform_inst(self, pid):
        return None

    def get_registered_star(self, name):
        return None

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None, contexts=None, **kw):
        self.calls.append({"pid": chat_provider_id, "prompt": prompt, "system": system_prompt, "contexts": contexts,
                           "has_contexts": contexts is not None})
        return types.SimpleNamespace(completion_text="阿木，到点啦", role="assistant")

    async def _old_llm(self, chat_provider_id=None, prompt=None, system_prompt=None):
        """老写法（单测里的假 context 都是这个签名）：没有 contexts 参数"""
        self.calls.append({"pid": chat_provider_id, "prompt": prompt, "system": system_prompt, "has_contexts": False})
        return types.SimpleNamespace(completion_text="到点啦", role="assistant")

    async def send_message(self, umo, chain):
        self.sent.append((umo, "".join(c.text for c in chain.chain if isinstance(c, Plain))))
        return True


class Host:
    def __init__(self, ctx):
        self.context = ctx


def bridge(ctx):
    return B.Bridge(Host(ctx))


print("[1 人格（promise-03）：4.29 的签名（带 conversation_persona_id）]")
pm = PM429()
b = bridge(Ctx(pm, CM({G1: Conv("猫娘")})))
info = run(b.persona_info(G1))
check(info["id"] == "猫娘" and info["prompt"] == "你是一只猫（编的人格）" and info["how"] == "resolve_selected_persona(4.29)",
      "回退检查：对话里用 /persona 设了「猫娘」→ 用它（老的只拿配置档案的默认人格）", info)
check(pm.asked[0] == ("resolve", G1, "猫娘"), "fishkit 先读了这个对话的 persona_id 再交给 AstrBot 去排先后", pm.asked)
check(set(info) == {"id", "prompt", "how"} and "开场白" not in json.dumps(info, ensure_ascii=False) and "喵" not in json.dumps(info, ensure_ascii=False),
      "人格自带的开场对话不带（复核：省 token、不是必需）", info)
check(run(b.persona(G1)) == "你是一只猫（编的人格）", "persona(umo) 照旧只回提示（老调用方不用改）")
check(b.last_persona and b.last_persona["id"] == "猫娘" and b.last_persona["how"] == "resolve_selected_persona(4.29)"
      and set(b.last_persona) == {"id", "how", "at"} and "7001" not in json.dumps({k: v for k, v in b.last_persona.items() if k != "at"}),
      "记下最近一次的人格和走的哪一路（体检「到点那句用的哪个人格」；不带 umo、没有号码）", b.last_persona)
pm = PM429(forced={G1: "严肃"})
info = run(bridge(Ctx(pm, CM({G1: Conv("猫娘")}))).persona_info(G1))
check(info["id"] == "严肃" and info["prompt"] == "说话简短（编的人格）", "会话管理里给这个会话设了人格（session_service_config）→ 它比对话里的优先", info)
info = run(bridge(Ctx(PM429(), CM({G1: Conv("[%None]")}))).persona_info(G1))
check(info["id"] == "[%None]" and info["prompt"] == "", "回退检查：这个对话设了 [%None]（不要人格）→ 不给人格（老的硬套上默认人格）", info)
info = run(bridge(Ctx(PM429(), CM({G1: Conv(None)}))).persona_info(G1))
check(info["id"] == "default" and info["prompt"] == "默认人格（编的）", "对话没设人格 → 配置档案的默认人格", info)
info = run(bridge(Ctx(PM429(), CM())).persona_info(G1))
check(info["id"] == "default" and info["prompt"] == "默认人格（编的）", "这个会话还没有对话（新会话）→ 默认人格", info)
pm = PM429(boom=True)
info = run(bridge(Ctx(pm, CM({G1: Conv("猫娘")}))).persona_info(G1))
check(info["prompt"] == "默认人格（编的）" and "default_persona" in info["how"] and info["how"].startswith("resolve_failed")
      and pm.asked[-1][0] == "default", "resolve_selected_persona 出错 → 退回配置档案的默认人格（以前的做法），how 写着走的哪一路", info)

print("\n[2 人格：4.30 的签名（只有 umo、platform_name）/ 更老的 / 什么都没有]")
pm = PM430(by_umo={U1: "严肃"})
info = run(bridge(Ctx(pm, CM({U1: Conv("猫娘")}))).persona_info(U1))
check(info["id"] == "严肃" and info["prompt"] == "说话简短（编的人格）" and info["how"] == "resolve_selected_persona(4.30)"
      and pm.asked == [("resolve", U1, "")], "4.30：按这个会话生效的配置（会话覆盖），不去读对话的 persona_id（签名里没有它）", (info, pm.asked))
info = run(bridge(Ctx(PM430(by_umo={G1: "[%None]"}))).persona_info(G1))
check(info["id"] == "[%None]" and info["prompt"] == "", "4.30：会话设成 [%None] → 不给人格（老的退回 DEFAULT_PERSONALITY）", info)
pm = PMOld()
info = run(bridge(Ctx(pm)).persona_info(G1))
check(info["prompt"] == "默认人格（编的）" and info["how"] == "default_persona" and pm.asked == [("default", G1, None)],
      "没有 resolve_selected_persona（更老的版本）→ get_default_persona_v3(umo)", (info, pm.asked))
info = run(bridge(Ctx()).persona_info(G1))
check(info == {"id": None, "prompt": "", "how": "none"}, "连 persona_manager 都没有 → 不给人格、不报错", info)
real = B.fk.session_persona


async def _boom(*a, **k):
    raise RuntimeError("fishkit 出错")


B.fk.session_persona = _boom
try:
    info = run(bridge(Ctx(PMOld())).persona_info(G1))
finally:
    B.fk.session_persona = real
check(info["prompt"] == "默认人格（编的）" and info["how"] == "default_persona", "fishkit 自己出错（本来不抛）→ 插件这一层退回老做法", info)

print("\n[3 最近的聊天（promise-16）：最多 6 条、合计 600 字、多模态只取文字]")
REM = "<system_reminder>User ID: 10001, Nickname: 阿木\nCurrent datetime: 2026-11-27 07:45 (CST), Weekday: Thursday</system_reminder>"
HIST = [
    {"role": "system", "content": "系统提示不要"},
    {"role": "user", "content": "最早的一句（应该被挤掉）"},
    {"role": "assistant", "content": "最早的回答（应该被挤掉）"},
    {"role": "user", "content": "明早8点提醒我起床"},
    {"role": "assistant", "content": "<think>想一想</think>好，明早8点叫你"},
    {"role": "user", "content": [{"type": "text", "text": "看这张图"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
                                 {"type": "text", "text": REM}]},
    {"role": "assistant", "content": None, "tool_calls": [{"id": "x", "type": "function", "function": {"name": "web_search", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "x", "content": "工具的结果不要"},
    {"role": "assistant", "content": [{"type": "think", "think": "x"}, {"type": "text", "text": "图收到了"}]},
    {"role": "user", "content": [{"type": "text", "text": "我已经起来了"}, {"type": "text", "text": REM.replace("07:45", "07:48")},
                                 {"type": "text", "text": "<Quoted Message>\n更早的一句\n</Quoted Message>"}]},
    {"role": "assistant", "content": "好的"},
]
b = bridge(Ctx(cm=CM({G1: Conv(history=HIST)})))
got = run(b.history(G1))
roles = [m["role"] for m in got]
texts = [m["content"] for m in got]
check(len(got) <= 6 and roles[0] == "user" and set(roles) <= {"user", "assistant"}, f"最多 6 条，user 打头（{len(got)} 条：{roles}）", got)
check("最早的一句（应该被挤掉）" not in json.dumps(got, ensure_ascii=False) and texts[-1] == "好的" and "[11-27 07:48 阿木] 我已经起来了" in texts,
      "取的是最近的几条、按时间顺序；他 5 分钟前说的「我已经起来了」在里面（带着记录里的时间和昵称）", texts)
js = json.dumps(got, ensure_ascii=False)
check("10001" not in js and "User ID" not in js and "system_reminder" not in js, "AstrBot 附的 <system_reminder> 只留时间和昵称：QQ 号不带", js)
check("看这张图" in js and "base64" not in js and "image_url" not in js, "多模态：只取文字，图不要", js)
check("工具的结果不要" not in js and "web_search" not in js and "系统提示不要" not in js, "工具调用、工具结果、system 都不要", js)
check("想一想" not in js and "图收到了" in js and "好，明早8点叫你" in js, "思考（<think>、type=think）不要", js)
check("更早的一句" not in js and "Quoted" not in js, "引用的那段（更早的话）不要", js)
LONG = [{"role": "user", "content": "长" * 1000}, {"role": "assistant", "content": "短的回答"}] * 2
got = run(bridge(Ctx(cm=CM({G1: Conv(history=LONG)}))).history(G1))
total = sum(len(m["content"]) for m in got)
check(got and total <= 600 and got[0]["role"] == "user" and got[0]["content"].endswith("…"), f"合计 ≤ 600 字（这次 {total} 字），太长的那条截短", [len(m["content"]) for m in got])
MANY = [{"role": r, "content": f"第{i}句"} for i in range(20) for r in ("user", "assistant")]
got = run(bridge(Ctx(cm=CM({G1: Conv(history=MANY)}))).history(G1))
check(len(got) == 6 and got[0] == {"role": "user", "content": "第17句"} and got[-1] == {"role": "assistant", "content": "第19句"},
      "条数多：只要最近 6 条", got)
got = SC.recent_chat([{"role": "assistant", "content": "只有它自己说的"}, {"role": "user", "content": "嗯"}])
check(got == [{"role": "user", "content": "嗯"}], "第一条是 assistant 的去掉（有的模型要 user 打头）", got)
check(SC.recent_chat([{"role": "user", "content": "没有时间的一句"}]) == [{"role": "user", "content": "没有时间的一句"}],
      "记录里没有时间：就不带时间（插件不编时间）")
for label, ctx in (("没有当前对话", Ctx(cm=CM())), ("读对话出错", Ctx(cm=CM({G1: Conv(history=HIST)}, boom=True))),
                   ("记录不是 JSON", Ctx(cm=CM({G1: Conv(history="{坏了")}))), ("没有 conversation_manager", Ctx())):
    check(run(bridge(ctx).history(G1)) == [], f"{label} → []（这句不带聊天，照常写）")

print("\n[4 llm：给了 contexts 才传这个参数]")
ctx = Ctx()
b = bridge(ctx)
out = run(b.llm("fake", "人格", "现在到点了", 30))
check(ctx.calls[-1]["has_contexts"] is False and out == "阿木，到点啦", "没给 contexts：不传这个参数", ctx.calls[-1])
chat = [{"role": "user", "content": "我已经起来了"}]
run(b.llm("fake", "人格", "现在到点了", 30, contexts=chat))
check(ctx.calls[-1]["contexts"] == chat and ctx.calls[-1]["contexts"] is not chat, "给了 contexts：原样传过去（拷一份）", ctx.calls[-1])
ctx = Ctx(old_llm=True)
check(run(bridge(ctx).llm("fake", "人格", "现在到点了", 30)) == "到点啦" and ctx.calls, "老的 llm_generate 没有 contexts 参数：不给 contexts 照样能用")

print("\n[5 跟 runner 接起来：用任务里存的 umo 查人格和最近的聊天]")


class RHost:
    def __init__(self, ctx):
        self.context = ctx
        self.t = NOW
        self.tz, self.tz_label = BJ, "北京时间"
        self.table = T.Table({}, BJ)
        self.holds = Hd.Holds({}, BJ)
        self.bridge = B.Bridge(self)
        self.events = []
        self.store = types.SimpleNamespace(data={"stats": {}}, event=lambda kind, text, now=None, **kw: self.events.append((kind, text)))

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


pm = PM429()
cm = CM({U1: Conv("猫娘", HIST)})
ctx = Ctx(pm, cm)
h = RHost(ctx)
r = R.Runner(h)
t, _ = h.table.add_task(G1, U1, "group", AMU, "阿木", "提醒他起床", NOW + 300, now=NOW)
h.t = NOW + 305
run(r.round())
call = ctx.calls[-1] if ctx.calls else {}
check(t["status"] == "done" and ctx.sent and pm.asked and pm.asked[0][1] == U1 and U1 in cm.asked,
      "人格和聊天都按任务里存的 umo 查（开了会话隔离时是「人_群」那个，不是群）", (pm.asked, cm.asked))
check(call.get("system") == "你是一只猫（编的人格）", "回退检查：写那句时系统提示是这个对话用的人格（老的是配置档案的默认人格）", call.get("system"))
check(call.get("contexts") and call["contexts"][-1]["content"] == "好的" and "[11-27 07:48 阿木] 我已经起来了" in [m["content"] for m in call["contexts"]],
      "回退检查：带上了这个对话最近几句聊天（他 5 分钟前说「我已经起来了」，模型看得到；老的只给这件事的状态）", call.get("contexts"))
check("现在到点了" in str(call.get("prompt")) and "我已经起来了" not in str(call.get("prompt")),
      "插件给的提示还是只有这件事的状态（E1：聊天放在 contexts，插件不往提示里抄、不写话）", call.get("prompt"))
sl = r.last_speak or {}
check(sl.get("persona") == "猫娘" and sl.get("persona_how") == "resolve_selected_persona(4.29)" and sl.get("history") == len(call.get("contexts") or [])
      and sl.get("model") == "fake" and h.store.data["stats"].get("speak_last") == sl
      and set(sl) == {"at", "model", "persona", "persona_how", "history"} and "7001" not in json.dumps({k: v for k, v in sl.items() if k != "at"}),
      "记下这次用的模型 / 人格 / 带了几句聊天（存档 stats 里也有一份；没有号码）", sl)
ctx = Ctx(PM429(), CM(), old_llm=True)
h = RHost(ctx)
r = R.Runner(h)
t, _ = h.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他关火", NOW + 300, now=NOW)
h.t = NOW + 305
run(r.round())
check(t["status"] == "done" and ctx.calls and ctx.calls[-1]["has_contexts"] is False and (r.last_speak or {}).get("history") == 0,
      "这个会话没有聊天记录：不传 contexts（llm_generate 是老签名也照常写、照常发）", ctx.calls[-1:])

# ───────── 11-27 第 7 批（promise-10）：到点在群里 @ 他之前，查他本人还在不在这个群 ─────────
print("\n[6 precheck 群里那一路：顺手查被提醒的人在不在群（只认接口明确说的）]")
import time  # noqa: E402

F = importlib.import_module(f"{d.name}.core.failure")
BOT = "60006"


class FakeBot:
    """aiocqhttp 的 CQHttp：call_action(action, **params)；member(uid) → 返回 dict 或抛异常（照 NapCat 的报错原文）"""

    def __init__(self, member=None, conns=1):
        self.calls = []
        self.member = member or (lambda uid: {"user_id": int(uid), "role": "member"})
        self._wsr_api_clients = {str(BOT + str(i)) if i else BOT: object() for i in range(conns)}

    async def call_action(self, action, **params):
        self.calls.append((action, dict(params)))
        if action == "get_login_info":
            return {"user_id": int(BOT), "nickname": "大肥鱼"}
        if action == "get_group_member_info":
            if str(params.get("user_id")) == BOT:
                return {"user_id": int(BOT), "shut_up_timestamp": 0}
            return self.member(str(params.get("user_id")))
        return {}


class BotCtx(Ctx):
    def __init__(self, bot):
        super().__init__()
        self.bot = bot

    def get_platform_inst(self, pid):
        return types.SimpleNamespace(bot=self.bot)


def member_calls(bot):
    return [p for a, p in bot.calls if a == "get_group_member_info" and str(p.get("user_id")) != BOT]


def gone(uid):
    raise RuntimeError(f"<ActionFailed status='failed', retcode=200, message='Error: 群(7001)成员{uid}不存在'>")


fb = FakeBot()
b = bridge(BotCtx(fb))
check(run(b.precheck("group", G1, AMU)) == ("", False, 0.0) and len(member_calls(fb)) == 1 and member_calls(fb)[0].get("no_cache") is True,
      "他在群里：照常发（查了一次他本人，no_cache）", fb.calls)
run(b.precheck("group", G1, AMU))
check(len(member_calls(fb)) == 1, "60 秒里再来：用记下的结论，不再查")
check("self_id" not in member_calls(fb)[0], "只连着一个号：不带 self_id（跟以前一样）")
fb = FakeBot(member=gone)
b = bridge(BotCtx(fb))
why1, d1, u1 = run(b.precheck("group", G1, AMU))
check(why1 == F.TARGET_UNSURE and d1 and u1 > time.time() + 50, "第一次说「成员不存在」：先不发，一分钟后再查（NapCat 查成员超时也会这么说）", (why1, d1, u1))
why2, d2, u2 = run(b.precheck("group", G1, AMU))
check(why2 == F.TARGET_LEFT and d2 and u2 == 0.0 and len(member_calls(fb)) == 2, "再查一次还说不存在 → 他不在这个群了（明确发不了）", (why2, member_calls(fb)))
run(b.precheck("group", G1, AMU))
check(len(member_calls(fb)) == 2, "「不在了」也记 60 秒")


def flaky(uid):
    raise RuntimeError(f"<ActionFailed status='failed', retcode=200, message='群(7001)成员{uid}获取失败 timeout'>")


for label, fn in (("获取失败（超时）", flaky), ("接口出错", lambda uid: (_ for _ in ()).throw(asyncio.TimeoutError())),
                  ("返回了空的", lambda uid: None)):
    fb = FakeBot(member=fn)
    b = bridge(BotCtx(fb))
    check(run(b.precheck("group", G1, AMU)) == ("", False, 0.0) and run(b.precheck("group", G1, AMU)) == ("", False, 0.0),
          f"{label}：一律当他还在（只有明确说不是成员才算）")
fb = FakeBot(member=gone)
b = bridge(BotCtx(fb))
check(run(b.precheck("group", G1, BOT)) == ("", False, 0.0) and not member_calls(fb), "提醒的是机器人自己（不会有这种事）：不查")
check(run(b.precheck("private", "napcat:FriendMessage:10001", AMU))[0] != F.TARGET_LEFT and not member_calls(fb), "私聊那一路不查群成员")
check(run(b.precheck("group", G1, "astrbot")) == ("", False, 0.0), "号不是数字（别的平台）：查不了，当他还在")
fb = FakeBot(conns=2)
b = bridge(BotCtx(fb))
run(b.precheck("group", G1, XC))
check(member_calls(fb) and member_calls(fb)[0].get("self_id") == BOT, "一个适配器连着好几个号：查的时候带上机器人自己的号（fishkit.call_onebot）", fb.calls)
fb_mute = FakeBot()


async def muted(action, **params):
    fb_mute.calls.append((action, dict(params)))
    if action == "get_login_info":
        return {"user_id": int(BOT)}
    if action == "get_group_member_info" and str(params.get("user_id")) == BOT:
        return {"user_id": int(BOT), "shut_up_timestamp": int(time.time()) + 600}
    return gone(params.get("user_id"))


fb_mute.call_action = muted
b2 = bridge(BotCtx(fb_mute))
why_m, d_m, _ = run(b2.precheck("group", G1, AMU))
check(why_m == F.MUTED and d_m and not member_calls(fb_mute), "机器人自己被禁言着：照旧先说禁言（不去查他）", (why_m, fb_mute.calls))

ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
