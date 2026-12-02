#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""main.py 那几个钩子的单测（不用装 AstrBot）：python tests/test_hooks.py [插件目录 默认上一层]
用一套假的 astrbot（只有 main.py / modules 用到的那几个名字）、假的事件、假的模型，把插件的钟钉死，直接调钩子：
  - v0.1.1 默认「有人找就醒」：它说了去睡以后，没叫它的话挡下；@ 它 / 私聊它的照常回，不发任何提示
  - 硬睡档（配置 wake.mode = hard）：照以前那样挡，但第一次挡住找它的人要发一句固定的系统提示（同一个人一晚一次）
  - 老用户的配置里没有 wake.mode 这一项 → 走新默认
  - 跟活人感一起装：它「叫停 / 刹车」以后在事件上留了「实际发出去的字」（alive_sent_text）→ 只从发出去的字里认承诺和「我去睡了」；
    没留这个字段 → 照旧用整段
  - 群主 / 群管理员（只认 OneBot 原始消息里的 sender.role）：在本群能叫醒、看本群全部、取消本群别人的，硬睡档里算「管理员 @」；
    群名片叫「群主」「管理员」的普通群友、别的插件拼的没有 post_type 的假事件都不算（防冒充）；basic.group_admin_rights 关了就不算
  - basic.groups 里没有这个群（或者关了私聊）：/说到做到 不列任何东西（AstrBot 管理员回一句「这里不归说到做到管」，别人不回）
  - basic.tz 留空 = 跟 AstrBot 配置里的 timezone（假 get_config 给 Asia/Tokyo → 按东京时间、账本也按它换天）；存了值的照旧
  - （11-27 promise-C1）发送前先存下要发的字：TTS / 文转图 / 合并转发把链换成 Record / Image / Node 以后照样认；
    AstrBot 插在最前面的「🤔 思考: …────」不认；报错文案（ERROR_HEADS、人格自定义报错、4.30 的 _llm_error_code）不当成它说的话；
    send_message_to_user 发到这个对话的字照样认（同一句只抽一次）、发到别的对话不管
  - （promise-02 / promise-17；v0.3.0）假的 on_llm_tool_respond(future_task)：模型这一轮用 AstrBot 自带的定时任务定了 → 这一轮不进表、不调模型认、记 yield 事件；
    工具报错 / 时间对不上 / 没调工具 / 关了 tasks.yield_to_future_task → 照记
  - （统一做法一.5）流式输出：发完那一步不来时从模型原文（on_llm_response）里认；两个都来只记一次
  - （promise-06）没说时间的答应，它当场说「查到了」→ 结案；（promise-13）没记上的原因都记成事件
  - （11-27 第 4 批 promise-01）认来源（origin_of）：主动聊天插件的伪事件、4.30 别的插件 run_turn 睡着时挡下（不叫醒、不记、不提示），
    AstrBot 定时任务 / 提醒插件的定时事件 / aiocqhttp 上的合成事件放行（也不叫醒）；不是真人的那一轮只认约束；
    入口闸门（统一做法一.5 追加输入）：入口就挡、等待钩子照抄（一条消息只记一次账）、入口时没叫它的不记 n、指令不算找它、
    收尾 handler 替天使之心收口；（promise-22）4.29.4 会话里关了本插件（假 sp）→ 钩子什么都不做；群管说了算让它安静 → 系统提示不发
  - （11-27 第 6 批 promise-05）说完「我去睡了」抽取还没回来就挡；抽取失败 / 超时 / 名额 / 看不懂 / 没核对上 → 照样挡；
    抽取说没有 → 撤掉；抽取给了别的种类 → 换成它的时长；关了 hold.instant → 老样子等抽取；它自己这一轮的话发送前不拦
  - （promise-C2）默认档被叫醒 = 临时醒 10 分钟：醒着期间照常、有人 @ 往后延（指令 / 活人感接话 / 定时任务不算）、
    没人找后台那一圈让它接着睡、管理员叫醒彻底结束；填 0 / 硬睡档老样子；面板 snapshot 带「临时醒着，还剩 x 分钟」
  - （第 8 批 体检）「/说到做到 体检」只读（不叫模型、不改配置）：AstrBot 管理员 / 本群 role=owner 的群主能看，普通群友、名片叫「群主」的、
    假事件被拒；同一个群 30 秒一次；群里只给全局的 + 本群的；不归它管的群只有 AstrBot 管理员能看；「/说到做到」第一行的体检汇总只给有权看的人；
    （promise-13）本人看得到自己在这个对话里最近没记上的；initialize / on_platform_loaded 之后的日志只有问题行（重复的不再写）
这里的事件 / 模型都是假的：AstrBot 的钩子顺序、活人感真的会不会留这个字段，这个文件验不了（要看 tests/e2e_astrbot.py 和真机）。
"""

import asyncio
import importlib
import json
import re
import shutil
import sys
import tempfile
import types
from datetime import datetime, timedelta
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
LOGS = []
TMP = Path(tempfile.mkdtemp(prefix="promise_hooks_"))


class _Logger:
    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append("WARN " + str(m))

    def debug(self, m):
        pass


class _Filter:
    """假的 filter：装饰器原样放行（main.py 在 import 时就写 filter.EventMessageType.ALL：给它一个）"""

    EventMessageType = types.SimpleNamespace(ALL="all", GROUP_MESSAGE="group", PRIVATE_MESSAGE="private")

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


class Record:
    """TTS 把一段 Plain 换成的语音（带着原文 text：AstrBot result_decorate 阶段，在所有发送前钩子之后）"""

    def __init__(self, text=""):
        self.text = text


class Image:
    """文转图：整条换成一张图（没有字）"""


class Node:
    """长回复包成的合并转发（content 里是原来的链）"""

    def __init__(self, content=None):
        self.content = list(content or [])


class Tool:
    def __init__(self, name):
        self.name = name


class TextContent:
    def __init__(self, text):
        self.type, self.text = "text", text


class ToolResult:
    """mcp 的 CallToolResult：AstrBot 把工具回的字包成 content=[TextContent]"""

    def __init__(self, text):
        self.content = [TextContent(text)]
        self.isError = False


class LResp:
    """LLMResponse：on_llm_response 拿到的"""

    def __init__(self, text, role="assistant", tools=None):
        self.completion_text, self.role, self.tools_call_name = text, role, list(tools or [])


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


class _SP:
    """假的 astrbot.api.sp（4.29.4 的 SharedPreferences）：WebUI「会话管理」按会话关插件写在 session_plugin_config，
    会话停用 / 关 AI 写在 session_service_config（fishkit.hook_allows / session_allows 读它）。data：{(umo, key): 值}"""

    def __init__(self):
        self.data = {}

    async def get_async(self, scope, scope_id, key, default=None):
        return self.data.get((scope_id, key), default)


SP = _SP()
_comp = _mod("astrbot.api.message_components", Plain=Plain, At=At)
_api = _mod("astrbot.api", logger=_Logger(), AstrBotConfig=dict, message_components=_comp, sp=SP)
_mod("astrbot.api.event", AstrMessageEvent=object, ResultContentType=_RCT, filter=_Filter(), MessageChain=MessageChain)
_mod("astrbot.api.provider", ProviderRequest=object)
_mod("astrbot.api.star", Context=object, Star=Star, StarTools=StarTools)
_mod("astrbot", api=_api)
sys.path.insert(0, str(d.parent))
M = importlib.import_module(f"{d.name}.main")
ck = importlib.import_module(f"{d.name}.core.clock")

RES = []
BJ = ck.BEIJING
G1, P1 = "napcat:GroupMessage:7001", "napcat:FriendMessage:10001"
AMU, XC, LW, BOSS, BOT = "10001", "20002", "30003", "90009", "60006"
NAMES = {AMU: "阿木", XC: "小橙", LW: "老王", BOSS: "管理员"}
NIGHT = datetime(2026, 11, 8, 23, 40, tzinfo=BJ).timestamp()


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


class Resp:
    def __init__(self, text):
        self.completion_text = text


class Ctx:
    def __init__(self):
        self.sent = []  # 插件自己主动发出去的 (umo, 文字, @谁)
        self.prompts = []  # 抽取时给模型的提示
        self.reply = '{"items": []}'

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {"admins_id": [BOSS]}

    async def get_current_chat_provider_id(self, umo):
        return "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        self.prompts.append(str(prompt))
        return Resp(self.reply)

    async def send_message(self, umo, chain):
        text = "".join(c.text for c in chain.chain if isinstance(c, Plain))
        at = next((c.qq for c in chain.chain if isinstance(c, At)), None)
        self.sent.append((umo, text, at))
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
    def __init__(self, uid, text="", gid="7001", directed=True, reply=None, extra=None, raw=None, name=None):
        self.uid, self.gid, self.message_str = uid, gid, text
        self.is_at_or_wake_command = directed
        self._extra = dict(extra or {})
        self._res = Res(reply) if reply is not None else None
        self.stopped = False
        self.no_llm = False
        self.call_llm = False  # AstrBot 事件上的同名属性（should_call_llm(True) 设上；fishkit.default_llm_blocked 读它）
        self.name = name
        self.message_obj = types.SimpleNamespace(raw_message=raw)  # aiocqhttp 上是 OneBot 原始事件（群身份只认这里的 sender.role）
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
        return self.name if self.name is not None else NAMES.get(self.uid, self.uid)

    def is_admin(self):
        return self.uid == BOSS

    def plain_result(self, text):
        return ("plain", text)

    def should_call_llm(self, v):
        self.no_llm = bool(v)  # AstrBot 的意思是「禁止默认模型请求」
        self.call_llm = bool(v)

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


def plugin(conf=None, now=NIGHT, ctx=None):
    ctx = ctx if ctx is not None else Ctx()
    p = M.FatfishPromise(ctx, conf if conf is not None else {})
    box = {"t": now}
    p.clock = lambda: box["t"]
    return p, ctx, box


def sleep_in(p, conv, scene, now, say="困了我去睡了"):
    rec, why = p.holds.declare(conv, conv, scene, "sleep", say, None, now=now)
    assert rec, why
    return rec


async def drain(p):
    for _ in range(5):
        jobs = list(p.runner.jobs)
        if not jobs:
            break
        await asyncio.gather(*jobs, return_exceptions=True)


async def main():
    print("[1 默认配置（没有 wake.mode 这一项）：它说了去睡 → 没叫它的不接，找它的照常回，不发提示]")
    for label, conf in (("配置是空的（老用户升级上来）", {}), ("配置里只有老的那几项", {"wake": {"admin_ats": 2, "people": 3}, "hold": {"enable": True}})):
        p, ctx, box = plugin(conf)
        sleep_in(p, G1, "group", NIGHT)
        box["t"] = NIGHT + 1200
        e0 = Ev(LW, "今天好冷", directed=False)
        await p.gate(e0)
        check(e0.stopped and not ctx.sent, f"{label}：没叫它的话 → 挡下（不叫模型），不发提示", (e0.stopped, ctx.sent))
        e1 = Ev(AMU, "帮我看看这个")
        await p.gate(e1)
        check(not e1.stopped and not ctx.sent and not p.holds.live(G1, box["t"]),
              f"回退检查：{label}：夜里有人 @ 它一次 → 不挡、照常回（老的不回、也没有任何提示）", (e1.stopped, ctx.sent))
        e2 = Ev(XC, "那我也问一个")
        await p.gate(e2)
        check(not e2.stopped, f"{label}：醒了以后别人找它也照常")
    p, ctx, box = plugin({})
    sleep_in(p, P1, "private", NIGHT, "我先睡了")
    box["t"] = NIGHT + 20
    e = Ev(AMU, "等等我还有事", gid="")
    await p.gate(e)
    check(not e.stopped and not ctx.sent, "回退检查：私聊里它说完「我先睡了」20 秒，他说「等等我还有事」→ 照常回", (e.stopped, ctx.sent))
    p, ctx, box = plugin({})
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 5
    e = Ev(AMU, "顺便问一下明天几点开会", reply="明天十点")
    await p.on_deco(e)
    check(e.get_result() is not None, "回退检查：它刚说完要睡、还在路上的那条是回 @ 它的人的 → 照常发出去")
    e = Ev(LW, "哈哈哈", directed=False, reply="笑死")
    await p.on_deco(e)
    check(e.get_result() is None, "还在路上的那条是接没叫它的话的 → 不发")

    print("\n[2 硬睡档（wake.mode = hard）：照以前那样挡，第一次挡住找它的人发一句系统提示]")
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    rec = sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e = Ev(AMU, "帮我看看这个")
    await p.gate(e)
    await drain(p)
    check(e.stopped and p.holds.live(G1, box["t"]), "硬睡档：一个人 @ 它 → 不回（照以前）")
    wake_at = ck.fmt(rec["until"], BJ, "%H:%M")
    check(len(ctx.sent) == 1 and ctx.sent[0][0] == G1 and ctx.sent[0][2] == AMU and "系统提示" in ctx.sent[0][1]
          and wake_at in ctx.sent[0][1] and "睡" in ctx.sent[0][1],
          f"回退检查：被挡的人收到一句系统提示（群里 @ 他；写着它睡了、大概 {wake_at} 回来）（老的无声无息）", ctx.sent)
    check("困了我去睡了" in (ctx.sent[0][1] if ctx.sent else ""), "提示里带着它当时说的那句", ctx.sent)
    e = Ev(AMU, "人呢")
    await p.gate(e)
    await drain(p)
    check(e.stopped and len(ctx.sent) == 1, "同一个人再找：还是不回，不再提示", ctx.sent)
    e = Ev(LW, "今天好冷", directed=False)
    await p.gate(e)
    await drain(p)
    check(e.stopped and len(ctx.sent) == 1, "没叫它的话被挡：不提示", ctx.sent)
    e = Ev(XC, "它怎么不理人")
    await p.gate(e)
    await drain(p)
    check(e.stopped and len(ctx.sent) == 2 and ctx.sent[1][2] == XC, "回退检查：另一个人第一次被挡 → 也提示他一次", ctx.sent)
    check(not ctx.prompts, "这些提示是固定的字，没有叫模型", ctx.prompts)
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    sleep_in(p, P1, "private", NIGHT, "我先睡了")
    box["t"] = NIGHT + 20
    e = Ev(AMU, "等等我还有事", gid="")
    await p.gate(e)
    await drain(p)
    check(e.stopped and len(ctx.sent) == 1 and ctx.sent[0][0] == P1 and ctx.sent[0][2] is None and "系统提示" in ctx.sent[0][1],
          "回退检查：硬睡档私聊里被挡 → 私聊里给他一句提示（不 @）", ctx.sent)
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    sleep_in(p, G1, "group", NIGHT)

    async def boom(umo, chain):
        raise RuntimeError("QQ 拒收")

    ctx.send_message = boom
    box["t"] = NIGHT + 1200
    e = Ev(AMU, "在吗")
    await p.gate(e)
    await drain(p)
    check(e.stopped, "提示发不出去：不影响挡（不报错）")

    print("\n[3 跟活人感一起装：只从真发出去的字里认]")
    full = "好 明早8点叫你起床 我先去睡了"
    task = {"type": "task", "what": "叫他起床", "when": "明早8点", "repeat": "", "via": "", "quote": "明早8点叫你起床"}
    hold = {"type": "hold", "kind": "sleep", "minutes": None, "quote": "我先去睡了"}
    DAY = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()

    async def said(extra, reply=full, user="明早8点叫我起床"):
        p, ctx, box = plugin({}, DAY)
        ctx.reply = json.dumps({"items": [task, hold]}, ensure_ascii=False)
        e = Ev(AMU, user, reply=reply, extra=extra)
        await p.after_sent(e)
        await drain(p)
        return p, ctx

    p, ctx = await said({})
    check(len(p.table.pending()) == 1 and p.holds.live(G1, DAY + 1), "（对照）没装活人感 / 没留这个字段：照旧从整段里认（记下叫醒、记下去睡）",
          (p.table.pending(), p.holds.live(G1, DAY + 1)))
    p, ctx = await said({"alive_sent_text": None})
    check(len(p.table.pending()) == 1 and p.holds.live(G1, DAY + 1), "字段在但是 None：照旧用整段")
    p, ctx = await said({"alive_sent_text": ""})
    check(not p.table.pending() and not p.holds.live(G1, DAY + 1) and not ctx.prompts,
          "回退检查：活人感叫停、一个字都没发出去（留的是空字）→ 什么都不认，连模型都不叫（老的照样记下叫醒和去睡）",
          (p.table.pending(), p.holds.live(G1, DAY + 1), ctx.prompts))
    p, ctx = await said({"alive_sent_text": "好 明早8点叫你起床"})
    check(len(p.table.pending()) == 1 and not p.holds.live(G1, DAY + 1),
          "回退检查：只发出去前半段「好 明早 8 点叫你起床」、后半段「我先去睡了」被叫停 → 记下叫醒，不记去睡",
          (p.table.pending(), p.holds.live(G1, DAY + 1)))
    check(ctx.prompts and "我先去睡了" not in ctx.prompts[-1], "回退检查：给抽取模型看的也只有发出去的那半段", ctx.prompts[-1:] if ctx.prompts else "")
    p, ctx = await said({"alive_sent_text": "我先去睡了"}, reply="我先去睡了 对了明早8点叫你起床")
    check(not p.table.pending() and p.holds.live(G1, DAY + 1), "回退检查：发出去的只有「我先去睡了」→ 只记去睡，没发出去的那句叫醒不记",
          (p.table.pending(), p.holds.live(G1, DAY + 1)))
    p, ctx = await said({"alive_sent_text": 12345})
    check(len(p.table.pending()) == 1, "字段里不是字（别的插件乱写）：当它没有，照旧用整段")

    class BadEv(Ev):
        def get_extra(self, k, default=None):
            if k == "alive_sent_text":
                raise RuntimeError("x")
            return super().get_extra(k, default)

    p, ctx, box = plugin({}, DAY)
    ctx.reply = json.dumps({"items": [task]}, ensure_ascii=False)
    e = BadEv(AMU, "明早8点叫我起床", reply=full)
    await p.after_sent(e)
    await drain(p)
    check(len(p.table.pending()) == 1, "读这个字段时出错：当它没有，照旧用整段（不因为它丢掉这句）")

    await group_admins()
    await not_here()
    await tz_follow()
    await heard_c1()
    await send_tool()
    await future_task()
    await streaming()
    await said_done()
    await origins()
    await entry_gate()
    await session_off()
    await instant_hold()
    await soft_awake()
    await doctor_cmd()
    await review_fixes()
    await noted_hold()


def onebot(uid, role, gid="7001", card="", post_type="message"):
    """NapCat 给的 OneBot 群消息（群身份只认这里的 sender.role）；post_type=None = 别的插件拼的假事件"""
    d = {"message_type": "group", "group_id": int(gid), "user_id": int(uid),
         "sender": {"user_id": int(uid), "nickname": NAMES.get(uid, uid), "card": card, "role": role}}
    if post_type:
        d["post_type"] = post_type
    return d


async def group_admins():
    print("\n[4 群主 / 群管理员：只认 QQ 给的身份；在本群能叫醒、看本群全部、取消本群别人的；改名片冒充不行]")
    G2 = "napcat:GroupMessage:7002"
    hard = {"mode": "hard", "people": 0}  # 硬睡、不靠人数叫醒：只有「管理员 @ 两次」叫得醒
    p, ctx, box = plugin({"wake": hard})
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    for t in ("醒醒", "快醒醒"):
        e = Ev(XC, t, raw=onebot(XC, "member", card="管理员"), name="管理员")
        await p.gate(e)
    await drain(p)
    check(e.stopped and p.holds.live(G1, box["t"]), "硬睡档：群名片叫「管理员」的普通群友 @ 两次 → 不算管理员 @，叫不醒", e.stopped)
    for t in ("醒醒", "快醒醒"):
        e = Ev(AMU, t, raw={"sender": {"user_id": int(AMU), "role": "owner"}}, name="群主")
        await p.gate(e)
    await drain(p)
    check(e.stopped and p.holds.live(G1, box["t"]), "别的插件拼的假事件（没有 post_type）里写 role=owner：不算", e.stopped)
    e = Ev(LW, "醒醒", raw=onebot(LW, "admin"))
    await p.gate(e)
    check(e.stopped and p.holds.live(G1, box["t"]), "本群群管 @ 一次：还不够（管理员要 @ 2 次）")
    e = Ev(LW, "醒醒啦", raw=onebot(LW, "admin"))
    await p.gate(e)
    await drain(p)
    back = (p.holds.d.get("hist") or [{}])[-1]
    check(not e.stopped and not p.holds.live(G1, box["t"]) and back.get("how") == "woke" and back.get("by_admin"),
          "回退检查：硬睡档里本群群管 @ 两次 → 算「管理员 @」，醒了（老的只认 AstrBot 管理员）", (e.stopped, back))
    p, ctx, box = plugin({"wake": hard, "basic": {"group_admin_rights": False}})
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    for t in ("醒醒", "醒醒啦"):
        e = Ev(LW, t, raw=onebot(LW, "admin"))
        await p.gate(e)
    await drain(p)
    check(e.stopped and p.holds.live(G1, box["t"]), "关了 basic.group_admin_rights：群管 @ 两次也不算管理员 @")
    p, ctx, box = plugin({})  # 默认档「有人找就醒」
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 30
    e = Ev(LW, "晚安", raw=onebot(LW, "admin"))
    await p.gate(e)
    check(e.stopped and p.holds.live(G1, box["t"]), "默认档：它刚说完去睡、群管回一句「晚安」→ 跟大家一样不算找它（不把它叫醒）")
    e = Ev(LW, "等等 还有个事", raw=onebot(LW, "admin"))
    await p.gate(e)
    check(not e.stopped and not p.holds.live(G1, box["t"]), "默认档：群管真找它 → 照常醒")

    p, ctx, box = plugin({}, NIGHT)
    t1, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", NIGHT + 3600, now=NIGHT)
    t2, _ = p.table.add_task(G2, G2, "group", XC, "小橙", "提醒他收快递", NIGHT + 5400, now=NIGHT)
    t3, _ = p.table.add_task(P1, P1, "private", AMU, "阿木", "提醒他看医生", NIGHT + 7200, now=NIGHT)
    admin_ev = lambda role="admin", **k: Ev(LW, raw=onebot(LW, role), **k)  # noqa: E731
    txt = p.cmd_text(admin_ev(), "全部", "")
    check("提醒他交作业" in txt and "收快递" not in txt and "看医生" not in txt, "回退检查：本群群管发「全部」→ 只列本群的（老的：只有管理员能看）", txt)
    check("阿*" in txt and "阿木" not in txt and "请私聊我" not in txt, "名字打码；不引群管去私聊看跨群的", txt)
    for card in ("群主", "管理员"):
        fake = Ev(XC, raw=onebot(XC, "member", card=card), name=card)
        check(p.cmd_text(fake, "全部", "") == "只有管理员能看全部。" and p.cmd_text(fake, "叫醒", "") == "只有管理员能叫醒。"
              and "不是你的" in p.cmd_text(fake, "取消", str(t1["n"])) and t1["status"] == "pending",
              f"防冒充：群名片叫「{card}」、role=member 的普通群友 → 看不了全部、叫不醒、取消不了别人的")
    fake = Ev(XC, raw={"sender": {"user_id": int(XC), "role": "owner"}})
    check(p.cmd_text(fake, "全部", "") == "只有管理员能看全部。", "没有 post_type 的假事件写 role=owner：不算")
    check(p.cmd_text(admin_ev(gid=""), "全部", "") == "只有管理员能看全部。", "私聊里没有群身份：群管在私聊里看不了全部")
    txt = p.cmd_text(admin_ev(), "取消", str(t2["n"]))
    check(t2["status"] == "pending" and "不是你的" in txt, "别的群的取消不了", txt)
    txt = p.cmd_text(admin_ev(), "取消", str(t3["n"]))
    check(t3["status"] == "pending" and "不是你的" in txt and "看医生" not in txt, "别人私聊里的取消不了（回话也不带内容）", txt)
    txt = p.cmd_text(admin_ev(), "取消", str(t1["n"]))
    check(t1["status"] == "cancelled" and "取消了" in txt, "回退检查：本群群管能取消本群别人的（老的：不是你的）", txt)
    sleep_in(p, G1, "group", NIGHT)
    sleep_in(p, G2, "group", NIGHT)
    txt = p.cmd_text(admin_ev("owner"), "叫醒", "")
    check("1 条（去睡 / 少说这类）结束了" in txt and not p.holds.live(G1, NIGHT + 1) and p.holds.live(G2, NIGHT + 1), "群主叫醒：只结束本群的", txt)
    evs = [x["text"] for x in p.store.data["events"]]
    check(any("群管理员" in x and "老*" in x for x in evs) and any("群主" in x and "老*" in x for x in evs)
          and not any(LW in x or "老王" in x for x in evs), "「最近发生的」里记着是哪个群管 / 群主做的（打码）", evs)
    p, ctx, box = plugin({"basic": {"group_admin_rights": False}}, NIGHT)
    p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", NIGHT + 3600, now=NIGHT)
    check(p.cmd_text(admin_ev(), "全部", "") == "只有管理员能看全部。", "关了 basic.group_admin_rights：群管就是普通群友")


async def not_here():
    print("\n[5 不归它管的群 / 私聊：/说到做到 不列任何东西]")
    p, ctx, box = plugin({"basic": {"groups": ["7002"]}}, NIGHT)
    p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", NIGHT + 3600, now=NIGHT)
    for op in ("", "全部", "取消"):
        e = Ev(AMU)
        outs = [x async for x in p.cmd(e, op, "1")]
        check(not outs and e.no_llm and p.table.pending(), f"回退检查：basic.groups 里没有这个群，普通群友发「/说到做到 {op}」→ 什么都不回、不取消，"
              "也不让 AstrBot 拿去叫模型（老的照样列出来）", outs)
    e = Ev(BOSS)
    outs = [x async for x in p.cmd(e, "全部", "")]
    txt = outs[0][1] if outs else ""
    check("这里不归说到做到管" in txt and "交作业" not in txt, "AstrBot 管理员：回一句「这里不归说到做到管」，不列东西", txt)
    outs = [x async for x in p.cmd(Ev(AMU, gid="7002"), "", "")]
    check(outs and "机器人在这儿没有答应你" in outs[0][1], "名单里的群照常回", outs)
    p, ctx, box = plugin({"basic": {"private": False}}, NIGHT)
    e = Ev(AMU, gid="")
    check(not [x async for x in p.cmd(e, "", "")] and e.no_llm, "关了私聊：私聊里发 /说到做到 也不回")
    outs = [x async for x in p.cmd(Ev(BOSS, gid=""), "", "")]
    check(outs and "这里不归说到做到管" in outs[0][1], "关了私聊：AstrBot 管理员私聊里发 → 告诉他这里不归它管", outs)


class TzCtx(Ctx):
    """AstrBot 配置里填了 timezone 的假 context（get_config 两版都有；4.29.4 只读默认配置）"""

    def __init__(self, tz):
        super().__init__()
        self.tz = tz

    def get_config(self, umo=None):
        return {"admins_id": [BOSS], "timezone": self.tz}


async def tz_follow():
    print("\n[6 时区：basic.tz 留空 = 跟 AstrBot 配置里的 timezone]")
    ctx = TzCtx("Asia/Tokyo")
    p = M.FatfishPromise(ctx, {})  # 新装：basic.tz 是默认的空
    check(p.tz_label == "Asia/Tokyo" and p.tz.utcoffset(None) == timedelta(hours=9) and p.table.tz is p.tz and p.holds.tz is p.tz,
          "回退检查：basic.tz 留空 + AstrBot 配的 Asia/Tokyo → 按东京时间算（标签 Asia/Tokyo；表和约束用的也是它）（老的：按北京时间）", p.tz_label)
    late = datetime(2026, 11, 8, 23, 30, tzinfo=BJ).timestamp()  # 北京 23:30 = 东京第二天 00:30
    check(p.ledger.day(late) == "2026-11-09", "花费账本也按插件的时区换天（东京已经是 11-09）", p.ledger.day(late))
    ctx.tz = "Asia/Shanghai"
    p.reload_conf()
    check(p.tz_label == "北京时间" and p.ledger.day(late) == "2026-11-08", "AstrBot 的时区改了：下一圈（reload_conf）就跟着换，不用重启")
    LOGS.clear()
    await p.initialize()
    await p.terminate()
    check(any("时区 北京时间（跟 AstrBot）" in x for x in LOGS), "开机日志写着时区跟的是 AstrBot", [x for x in LOGS if "已启用" in x])
    p2 = M.FatfishPromise(TzCtx("Asia/Tokyo"), {"basic": {"tz": "Asia/Shanghai"}})
    check(p2.tz_label == "北京时间", "老用户存着 Asia/Shanghai（以前的默认）：照旧按北京时间，不跟 AstrBot")
    p3 = M.FatfishPromise(Ctx(), {})
    check(p3.tz_label == "北京时间" and p3._tz_from == "default", "AstrBot 那边读不到时区：按北京时间（不是「跟服务器」）")
    p4 = M.FatfishPromise(TzCtx("UTC-5"), {"basic": {"tz": "  "}})
    check(p4.tz_label == "UTC-5", "basic.tz 只填了空格：一样当留空，跟 AstrBot")
    LOGS.clear()
    p5 = M.FatfishPromise(TzCtx("Asia/Beijing"), {})
    check(p5.tz_label == "北京时间" and any("认不出 AstrBot 的时区" in x and "系统设置" in x and "安装 Pip 库" in x for x in LOGS),
          "AstrBot 里写了认不出的时区（Asia/Beijing）：先按北京时间，日志说清楚是 AstrBot 那边的、时区在「系统设置」、tzdata 在「安装 Pip 库」装", LOGS[-2:])


# ───────── 11-27 第 3 批：说出口的字取对（promise-C1）、future_task 让路（promise-02）、流式兜底、兑现结案（promise-06）─────────
DAY = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()
WAKE = {"type": "task", "what": "叫他起床", "when": "明早8点", "repeat": "", "via": "", "quote": "明早8点叫你起床"}
SAY, ASK = "好 明早8点叫你起床", "明早8点叫我起床"


def items(*xs):
    return json.dumps({"items": list(xs)}, ensure_ascii=False)


def events(p, kind=None):
    return [e for e in p.store.data["events"] if kind is None or e.get("kind") == kind]


async def sent(p, e, deco=True):
    """走一遍发送前（存字）→ 发完 → 等后台抽完"""
    if deco:
        await p.on_deco(e)
    await p.after_sent(e)
    await drain(p)


async def heard_c1():
    print("\n[7 promise-C1：TTS / 文转图 / 合并转发 / 思考 / 报错 —— 认它真说出口的字]")
    swaps = (
        ("TTS 把字换成了语音（链里只剩 Record）", lambda: [Record(SAY)]),
        ("文转图（链里只剩一张图）", lambda: [Image()]),
        ("长回复包成合并转发（链里只剩 Node）", lambda: [Node([Plain(SAY)])]),
        ("语音被单独发走了（发完那一步链里只剩 @）", lambda: [At(AMU)]),
    )
    for label, swap in swaps:
        p, ctx, box = plugin({}, DAY)
        ctx.reply = items(WAKE)
        e = Ev(AMU, ASK, reply=SAY)
        await p.on_deco(e)  # 发送前：存下要发的字
        e._res.chain = swap()  # AstrBot 在所有发送前钩子之后才换（钩子看不到）
        await sent(p, e, deco=False)
        check(len(p.table.pending()) == 1 and len(ctx.prompts) == 1 and SAY in ctx.prompts[0],
              f"回退检查：{label} → 照样记下叫醒（老的：链里没有 Plain，一句都认不出、日志里也没有）", (p.table.pending(), ctx.prompts))
    for label, chain, want in (("没存下、链里只有语音：语音带着原文", [Record(SAY)], 1),
                               ("没存下、链里只有合并转发：转发里的字", [Node([Plain(SAY)])], 1),
                               ("没存下、链里只有一张图：认不出（只打一行 debug，不报错）", [Image()], 0)):
        p, ctx, box = plugin({}, DAY)
        ctx.reply = items(WAKE)
        e = Ev(AMU, ASK, reply=SAY)
        e._res.chain = chain
        LOGS.clear()
        await sent(p, e, deco=False)
        check(len(p.table.pending()) == want and len(ctx.prompts) == want and not [x for x in LOGS if x.startswith("WARN")], label, (ctx.prompts, LOGS))
    head = Plain("🤔 思考: 用户问我困不困，我可以说我先去睡了\n\n────\n")
    p, ctx, box = plugin({}, DAY)
    e = Ev(AMU, "你困吗", reply="还好，不困")
    e._res.chain = [head, Plain("还好，不困")]
    await sent(p, e, deco=False)
    check(not ctx.prompts and not p.holds.live(G1, DAY + 1), "回退检查：链首有「🤔 思考: …────」（显示思考过程）→ 不从思考里认（老的：思考里一句「我先去睡了」就当它真去睡了）",
          (ctx.prompts, p.holds.live(G1, DAY + 1)))
    p, ctx, box = plugin({}, DAY)
    e = Ev(AMU, "你困吗", reply="还好，不困")
    await p.on_deco(e)
    e._res.chain.insert(0, head)  # AstrBot 在发送前钩子之后才插思考
    await sent(p, e, deco=False)
    check(not ctx.prompts, "发送前存下的那份里本来就没有思考：照样不认")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(WAKE)
    await sent(p, Ev(AMU, ASK, reply=SAY, extra={"alive_sent_text": ""}))
    check(not p.table.pending() and not ctx.prompts, "发送前存过字、活人感留的是空字（一个字都没发出去）→ 还是不认、不叫模型（[3] 的老规矩）")

    errs = (
        ("AstrBot 的报错开头（LLM 响应错误:）", "LLM 响应错误: 请求超时 明早8点提醒你", {}),
        ("4.30 的报错（Error occurred during AI execution.）", "Error occurred during AI execution.\nLLM 请求失败：明早8点叫你起床", {}),
        ("人格自定义的报错文案", "呜呜脑子坏了 明早8点叫你起床", {"persona_custom_error_message": "呜呜脑子坏了 明早8点叫你起床"}),
        ("4.30 请求前就失败（_llm_error_code）", SAY, {"_llm_error_code": "execution_failed"}),
        ("活人感留的字其实是报错", SAY, {"alive_sent_text": "LLM 响应错误: 明早8点叫你起床"}),
    )
    for label, reply, extra in errs:
        p, ctx, box = plugin({}, DAY)
        ctx.reply = items(WAKE)
        t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他关火", DAY - 3000, now=DAY - 3600)
        p.table.failed(t, "QQ 没连上", DAY - 60, final=True)
        e = Ev(AMU, ASK, reply=reply, extra=dict(extra, **{M.SHOWN_KEY: {"apo": [t["n"]], "prom": [], "notes": [], "backs": []}}))
        await sent(p, e)
        check(not ctx.prompts and not p.table.pending() and t["apology"] == "owed",
              f"回退检查：{label} → 不当成它说的话：不抽、不调模型；给它看过的道歉也不算说过（老的：报错里的「提醒你」也去抽）",
              (ctx.prompts, t["apology"]))
    p, ctx, box = plugin({}, DAY)
    t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他关火", DAY - 3000, now=DAY - 3600)
    p.table.failed(t, "QQ 没连上", DAY - 60, final=True)
    await sent(p, Ev(AMU, "在吗", reply="在的，刚才没提醒到你关火，对不起", extra={M.SHOWN_KEY: {"apo": [t["n"]], "prom": [], "notes": [], "backs": []}}))
    check(t["apology"] == "told", "（对照）正常回了一句：道歉算说过了")


class WakeEv(Ev):
    """4.30 定时任务到点唤醒的那一轮（AgentWakeupEvent：event_kind = agent_wakeup、source = cron）"""
    event_kind = "agent_wakeup"
    source = "cron"


async def send_tool():
    print("\n[8 send_message_to_user：发到这个对话的字也是它说出口的话（同一句只抽一次）]")
    SENT_OK = ToolResult("Message sent to session napcat:GroupMessage:7001")
    args = {"messages": [{"type": "plain", "text": SAY}]}
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(WAKE)
    e = Ev(AMU, ASK, reply=SAY)
    await p.on_tool(e, Tool("send_message_to_user"), args, SENT_OK)
    await drain(p)
    check(len(p.table.pending()) == 1 and len(ctx.prompts) == 1,
          "回退检查：模型用 send_message_to_user 发了「好 明早8点叫你起床」→ 照样记下（最终回复跟它一样时 AstrBot 不触发发完那一步；老的一句都认不出）",
          ctx.prompts)
    await sent(p, e)
    check(len(ctx.prompts) == 1 and len(p.table.pending()) == 1, "最终回复也是这句、发完那一步又来了（比如开了 TTS）：同一句不再抽（不多花一次钱）", ctx.prompts)
    for label, a2, res, ev in (
        ("发到别的群（session 写全了）", {"session": "napcat:GroupMessage:7002", "messages": args["messages"]}, SENT_OK, None),
        ("发到别的群（只给了群号，跟 AstrBot 一样补全）", {"session": "7002", "messages": args["messages"]}, SENT_OK, None),
        ("工具报错了（error: 开头，什么都没发出去）", args, ToolResult("error: messages parameter is empty or invalid."), None),
        ("没有结果", args, None, None),
        ("AstrBot 定时任务到点唤醒的那一轮（4.30 AgentWakeupEvent）", args, SENT_OK, WakeEv(AMU, "", reply=SAY)),
    ):
        p, ctx, box = plugin({}, DAY)
        ctx.reply = items(WAKE)
        e = ev or Ev(AMU, ASK, reply=SAY)
        await p.on_tool(e, Tool("send_message_to_user"), a2, res)
        await drain(p)
        check(not ctx.prompts and not p.table.pending(), f"{label} → 不管", ctx.prompts)
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(WAKE)
    multi = {"messages": [{"type": "plain", "text": "好"}, {"type": "image", "url": "http://127.0.0.1/a.png"}, {"type": "plain", "text": "明早8点叫你起床"}]}
    await p.on_tool(Ev(AMU, ASK, reply="嗯"), Tool("send_message_to_user"), multi, SENT_OK)
    await drain(p)
    check(len(p.table.pending()) == 1 and ctx.prompts and "好 明早8点叫你起床" in ctx.prompts[0], "发了好几段（中间夹着图）：几段字拼起来认", ctx.prompts)
    p, ctx, box = plugin({}, DAY)
    await p.on_tool(Ev(AMU, ASK, reply=SAY), Tool("web_search"), {"query": "明早8点提醒你"}, ToolResult("结果……"))
    await drain(p)
    check(not ctx.prompts, "别的工具（搜索之类）：不管")


async def future_task():
    print("\n[9 promise-02 / v0.3.0（Mario 定的）：模型这一轮用 AstrBot 自带的 future_task 定了提醒 → 这一轮整个交给 AstrBot（不记、也不调模型认）]")
    meet = {"type": "task", "what": "提醒他开会", "when": "明早8点", "repeat": "", "via": "", "quote": "明早8点提醒你开会"}
    daily = {"type": "task", "what": "提醒他开会", "when": "每天早上8点", "repeat": "每天", "via": "", "quote": "每天早上8点提醒你开会"}
    one = {"action": "create", "run_once": True, "run_at": "2026-11-09T08:00:00+08:00", "note": "提醒阿木开会"}
    every = {"action": "create", "cron_expression": "0 8 * * *", "note": "每天提醒阿木开会"}
    OK1 = ToolResult("Scheduled future task abc (active_agent_task) one-time at 2026-11-09 08:00:00+08:00.")
    OFF = {"tasks": {"yield_to_future_task": False}}  # 关掉「这一轮就不记」：不让，两边都记（跟 v0.2 里关掉一样）

    async def turn(tool_args=None, result=OK1, it=meet, conf=None, ctx=None, bot="好的 明早8点提醒你开会", user="明早8点提醒我开会"):
        p, c, box = plugin(conf or {}, DAY, ctx=ctx)
        c.reply = items(it)
        e = Ev(AMU, user, reply=bot)
        if tool_args is not None:
            await p.on_tool(e, Tool("future_task"), tool_args, result)
        LOGS.clear()
        await sent(p, e)
        return p, c

    p, c = await turn(one)
    ys = events(p, "yield")
    check(not p.table.pending() and not c.prompts,
          "回退检查：先 future_task(create, run_at=明早 8 点) 再说「好的明早8点提醒你开会」→ 不进表，而且这一轮不调模型去认（老的：先抽一次再比时间）",
          (p.table.pending(), c.prompts))
    check(p.ledger.used("extract", now=DAY) == 0, "这一轮认它答应了什么的次数一次都没占（不花钱）")
    check(ys and ys[-1].get("cat") == "future_task" and ys[-1].get("uk", "").startswith("u:") and ys[-1].get("ck", "").startswith("c:")
          and not re.search(r"\d", ys[-1]["uk"] + ys[-1]["ck"]) and "AstrBot 自带的定时任务" in ys[-1]["text"] and "这里不记" in ys[-1]["text"]
          and AMU not in ys[-1]["text"] and "阿木" not in ys[-1]["text"],
          "记了一条 yield 事件（cat=future_task，带打码的人键 / 对话键，字里没有原号、名字）", ys[-1:])
    check(any("交给 AstrBot" in x and "定时任务" in x for x in LOGS), "日志一行：这一轮交给 AstrBot 自带的定时任务", [x for x in LOGS if "定时任务" in x])
    p, c = await turn(one, result=ToolResult("error: run_at must be ISO datetime, e.g., 2026-02-02T08:00:00+08:00"))
    check(len(p.table.pending()) == 1 and not events(p, "yield") and c.prompts, "future_task 报错了（error: 开头，AstrBot 没定上）→ 照认、照记（不白交出去）")
    p, c = await turn(None)
    check(len(p.table.pending()) == 1 and not events(p, "yield"), "这一轮没调 future_task → 照记")
    p, c = await turn(every, ToolResult("Scheduled future task abc (active_agent_task) expression '0 8 * * *' (next 2026-11-09 08:00:00+08:00)."),
                      it=daily, bot="好 以后每天早上8点提醒你开会", user="以后每天早上8点提醒我开会", ctx=TzCtx("Asia/Shanghai"))
    check(not p.table.pending() and events(p, "yield") and not c.prompts, "cron「0 8 * * *」定成了 + 它答应的也是每天 8 点 → 这一轮交给 AstrBot、不去认")
    p, c = await turn(dict(one, run_at="2026-11-09T09:00:00+08:00"))
    check(not p.table.pending() and events(p, "yield") and not c.prompts,
          "（v0.3.0）future_task 定的是 9 点、嘴上说的是 8 点（时间对不上）→ 照样整轮交给 AstrBot（不再比时间：工作日 / 每周 / 差 10 分钟以上的不会再提醒两次）")
    p, c = await turn(every)
    check(not p.table.pending() and not c.prompts, "它答应的是一次性的、future_task 定的是每天的 → 也整轮交给 AstrBot")
    bot2 = "好的 明早8点提醒你开会，我先去睡了"
    p, c = await turn(one, bot=bot2)
    check(not p.table.pending() and not c.prompts and p.holds.live(G1, DAY + 1) and p.holds.live(G1, DAY + 1)[0].get("provisional"),
          "同一句句尾说了「我去睡了」：不调模型，照样按规则马上记上（交给 AstrBot 的只是到点的事）", p.holds.live(G1, DAY + 1))
    p, c = await turn({"action": "list"}, ToolResult("No cron jobs found."))
    check(len(p.table.pending()) == 1, "future_task 只是 list / delete：不算定了，照记")
    p, c = await turn({"action": "edit", "job_id": "abc", "run_at": "2026-11-09T08:05:00+08:00"}, ToolResult("Updated future task abc (active_agent_task)."))
    check(not p.table.pending() and events(p, "yield"), "future_task(edit) 改成功了 → 也算这一轮定了，交给 AstrBot")
    p, c = await turn({"action": "create", "run_once": True, "run_at": "明天早上8点", "note": "x"}, ToolResult("Scheduled future task abc."))
    check(not p.table.pending() and events(p, "yield"), "不再看它定的是几点：工具说定成了就算这一轮定了（run_at 写成什么样都一样）")
    # 先发 send_message_to_user、后调 future_task（同一批工具调用）：发的那一刻已经交去认了，认回来时看得到后来记的那件 → 丢掉到点的事
    p, c, box = plugin({}, DAY)
    c.reply = items(meet)
    e = Ev(AMU, "明早8点提醒我开会", reply="嗯")
    await p.on_tool(e, Tool("send_message_to_user"), {"messages": [{"type": "plain", "text": "好的 明早8点提醒你开会"}]},
                    ToolResult("Message sent to session napcat:GroupMessage:7001"))
    await p.on_tool(e, Tool("future_task"), one, OK1)
    await drain(p)
    check(not p.table.pending() and events(p, "yield"), "先用 send_message_to_user 答应、再调 future_task：认回来也丢掉到点的事，记一条 yield")

    print("\n[9b 关掉「AstrBot 的定时任务这一轮定了，这一轮就不记」：不让，两边都记（跟 v0.2 里关掉一样）]")
    for label, args in (("明早 8 点（时间对得上）", one), ("9 点（时间对不上）", dict(one, run_at="2026-11-09T09:00:00+08:00")), ("每天的 cron", every)):
        p, c = await turn(args, conf=OFF)
        check(len(p.table.pending()) == 1 and not events(p, "yield") and c.prompts,
              f"关着、future_task 定的是{label}：照认、照记进表（不让），不记 yield", (p.table.pending(), events(p, "yield")))
    p, c, box = plugin(OFF, DAY)
    c.reply = items(meet)
    e = Ev(AMU, "明早8点提醒我开会", reply="嗯")
    await p.on_tool(e, Tool("send_message_to_user"), {"messages": [{"type": "plain", "text": "好的 明早8点提醒你开会"}]},
                    ToolResult("Message sent to session napcat:GroupMessage:7001"))
    await p.on_tool(e, Tool("future_task"), one, OK1)
    await drain(p)
    check(len(p.table.pending()) == 1 and not events(p, "yield"), "关着、先发 send_message_to_user 再调 future_task：认回来照记（不丢）")
    check(not hasattr(M.Runner, "_yield_to") and not hasattr(importlib.import_module(f"{M.__name__.rsplit('.', 1)[0]}.core.table"), "same_as_future"),
          "比时间那一套（只让同一时间的那件）删了：开关只有「整轮让」和「不让」两档")
    p, c = await turn(one)
    st = p.table.state_for(AMU, G1, DAY + 60)
    text, _ = M.turn_block(st, [], [], DAY + 60, BJ, "北京时间", AMU, "明早8点提醒我开会")
    check("future_task" not in text and "定时任务" not in text and "工具" not in text,
          "给模型的状态里不加任何话（不去教它该用哪个工具，E1）", text)


class StreamCtx(Ctx):
    """AstrBot 配置里开着流式输出（provider_settings.streaming_response）"""

    def get_config(self, umo=None):
        return {"admins_id": [BOSS], "provider_settings": {"streaming_response": True}}


async def streaming():
    print("\n[10 流式输出（统一做法一.5）：发完那一步不来，从模型原文里认；两个都来只记一次]")
    p, ctx, box = plugin({}, DAY, ctx=StreamCtx())
    ctx.reply = items(WAKE)
    e = Ev(AMU, ASK, reply=SAY)
    LOGS.clear()
    await p.on_resp(e, LResp(SAY))
    await drain(p)
    check(len(p.table.pending()) == 1 and len(ctx.prompts) == 1, "回退检查：开着流式、发完那一步没来 → 从模型原文里照样记下（老的：一句都认不出）", ctx.prompts)
    line = [x for x in LOGS if "流式输出开着" in x]
    check(len(line) == 1 and "发送前复查这一轮做不了，承诺从模型原文里认" in line[0] and "7001" not in line[0], "日志说一声「流式输出开着：发送前复查这一轮做不了，承诺从模型原文里认」（对话打码）", line)
    await sent(p, e)
    check(len(ctx.prompts) == 1, "发完那一步后来也来了：同一句只记一次", ctx.prompts)
    await p.on_resp(e, LResp(SAY))
    await p.on_resp(e, LResp("好 明早8点叫你起床 "))
    await drain(p)
    check(len(ctx.prompts) == 1, "4.30 一轮里模型回完来了好几次、字一样（空白不同也算）：只抽一次", ctx.prompts)
    e2 = Ev(AMU, "那后天呢", reply="x")
    await p.on_resp(e2, LResp("后天也是晴天"))
    check(sum("流式输出开着" in x for x in LOGS) == 1, "同一个对话今天只说一次")
    for label, ev, resp in (
        ("这一步是去调工具（tools_call_name 不空）", Ev(AMU, ASK, reply=SAY), LResp(SAY, tools=["future_task"])),
        ("报错（role=err）", Ev(AMU, ASK, reply=SAY), LResp("Error occurred during AI execution. 明早8点叫你起床", role="err")),
        ("被叫停（Output stopped.）", Ev(AMU, ASK, reply=SAY), LResp("Output stopped.")),
        ("4.30 的 _llm_error_code", Ev(AMU, ASK, reply=SAY, extra={"_llm_error_code": "x"}), LResp(SAY)),
        ("这一轮 event 上 enable_streaming=False（这一轮不流式）", Ev(AMU, ASK, reply=SAY, extra={"enable_streaming": False}), LResp(SAY)),
    ):
        p, ctx, box = plugin({}, DAY, ctx=StreamCtx())
        ctx.reply = items(WAKE)
        await p.on_resp(ev, resp)
        await drain(p)
        check(not ctx.prompts and not p.table.pending(), f"{label} → 模型回完那一步不认", ctx.prompts)
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(WAKE)
    LOGS.clear()
    await p.on_resp(Ev(AMU, ASK, reply=SAY), LResp(SAY))
    await drain(p)
    check(not ctx.prompts and not [x for x in LOGS if "流式" in x], "没开流式（默认）：模型回完那一步什么都不做，照旧等发完那一步")


async def said_done():
    print("\n[11 promise-06：没说时间的答应，它当场说「查到了」→ 结案；（promise-13）没记上的都记成事件]")
    p, ctx, box = plugin({}, DAY)
    pr, _ = p.table.add_promise(G1, G1, "group", AMU, "阿木", "帮他查明天的天气", "等会帮你查", "明天下雨吗", DAY - 600)
    ctx.reply = items({"type": "done", "id": pr["n"], "quote": "查到了，明天是晴天"})
    await sent(p, Ev(AMU, "查到了吗", reply="查到了，明天是晴天，最高 15 度"))
    check(len(ctx.prompts) == 1 and pr["status"] == "done" and pr["hist"][-1]["by"] == "said",
          "回退检查：他挂着「帮他查明天的天气」、它说「查到了，明天是晴天」→ 抽一次、结案（老的：不筛，挂满 3 天 / 3 次才过期）", (ctx.prompts, pr))
    check(f"#{pr['n']} 没说时间：帮他查明天的天气" in ctx.prompts[0], "抽取时给模型看了他挂着的那件（编号 + 没说时间）", ctx.prompts[:1])
    check(any(x["kind"] == "done" and "自己说做完了" in x["text"] and "阿木" not in x["text"] for x in events(p)), "「最近发生的」记了一笔（打码）", events(p)[-2:])
    check(p.ledger.used("extract", now=DAY) == 1, "多出来的这次抽取算进抽取的名额")
    check(p.table.state_for(AMU, G1, DAY + 3600)["promises"] == [], "结了案：之后不再在状态里提「你答应过他……」")
    p, ctx, box = plugin({}, DAY)
    await sent(p, Ev(AMU, "你在干嘛", reply="找到了一个好玩的游戏"))
    check(not ctx.prompts, "他没挂着没说时间的答应：说「找到了」不筛（平时不多花钱）", ctx.prompts)
    p, ctx, box = plugin({}, DAY)
    xp, _ = p.table.add_promise(G1, G1, "group", XC, "小橙", "帮他查快递", "等会帮你查", "", DAY - 600)
    await sent(p, Ev(AMU, "查到了吗", reply="查到了，明天是晴天"))
    check(not ctx.prompts and xp["status"] == "pending", "挂着的是小橙的、跟它说话的是阿木：不筛、不动小橙那件")
    ctx.reply = items({"type": "done", "id": xp["n"], "quote": "查到了"}, WAKE)
    await sent(p, Ev(BOSS, "明早8点叫我起床", reply="查到了 好 明早8点叫你起床"))
    rj = events(p, "reject")
    check(xp["status"] == "pending" and rj and rj[-1].get("cat") == "id" and rj[-1].get("uk", "").startswith("u:"),
          "管理员这一轮抽出了小橙那件的 done：不替别人结案，记一条「没记上」（cat=id）", rj[-1:])
    check(len(p.table.pending()) == 1, "同一句里的叫醒照记")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(dict(WAKE, when="下下下个月某天", quote="几分钟后叫你起床"))
    await sent(p, Ev(AMU, "过会儿叫我起床", reply="好 几分钟后叫你起床"))
    rj = events(p, "reject")
    check(rj and rj[-1].get("cat") == "when" and rj[-1].get("ck", "").startswith("c:") and "时间没看懂" in rj[-1]["text"]
          and "阿*" in rj[-1]["text"] and "阿木" not in rj[-1]["text"] and "7001" not in rj[-1]["text"],
          "回退检查：核对没通过（时间没看懂）→ 记一条「没记上」事件（cat=when、打码的人键 / 对话键、它那句的前 20 个字）（老的只有日志）", rj[-1:])
    p, ctx, box = plugin({"tasks": {"max_pending": 1}}, DAY)
    p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他喝水", DAY + 7200, now=DAY)
    ctx.reply = items(WAKE)
    await sent(p, Ev(AMU, ASK, reply=SAY))
    rj = events(p, "reject")
    check(rj and rj[-1].get("cat") == "full" and rj[-1].get("uk", "").startswith("u:") and "挂着 1 件" in rj[-1]["text"],
          "挂满了记不上：cat=full（字里写着原因）", rj[-1:])


# ───────── 11-27 第 4 批：认出伪事件（promise-01）、入口闸门（4.30 追加输入）、会话开关（promise-22）─────────
class CommandFilter:
    """AstrBot 的指令过滤器（fishkit.is_command 按类名认：唤醒阶段写进 extra 的 activated_handlers）"""


def cmd_extra(**kw):
    return dict(kw, activated_handlers=[types.SimpleNamespace(event_filters=[CommandFilter()])])


class ProactiveMessageEvent(Ev):
    """主动聊天类插件（proactive_chat）造的伪事件：类名带 Proactive、message_id 以 proactive: 开头、raw_message=None，
    发送人填的是群里最后说话的那个人、is_at_or_wake_command=True；它自己派发等待钩子 / 发送前 / 发完（不走入口）"""

    def __init__(self, uid, text="", **kw):
        super().__init__(uid, text, **kw)
        self.message_obj.message_id = "proactive:a1b2"


class AioEv(Ev):
    """aiocqhttp 上的事件（平台名 aiocqhttp：fishkit 才看 raw_message 像不像 OneBot 给的）"""

    def get_platform_name(self):
        return "aiocqhttp"


class PluginWakeEv(Ev):
    """4.30 别的插件 ctx.agent.run_turn 发起的那一轮（AgentWakeupEvent：source = plugin；只经过等待钩子）"""
    event_kind = "agent_wakeup"
    source = "plugin"
    source_id = "astrbot_plugin_someone"


class BgWakeEv(Ev):
    """4.30 后台工具任务回来唤醒（source = background_task，发送人复制的是当初那个人）"""
    event_kind = "agent_wakeup"
    source = "background_task"


class SubWakeEv(Ev):
    """4.30 子代理交结果（source = plugin、source_id = subagent）"""
    event_kind = "agent_wakeup"
    source = "plugin"
    source_id = "subagent"


class CronMessageEvent(Ev):
    """4.29.4 的定时任务事件（别的插件也会拼一个当「用户消息」）"""


SAY_SLEEP = "好 明早8点叫你起床 我先去睡了"
HOLD_SLEEP = {"type": "hold", "kind": "sleep", "minutes": None, "quote": "我先去睡了"}


async def origins():
    print("\n[12 promise-01：别的插件 / AstrBot 造的事件 —— 认出来源；不算找它（不叫醒、不记、不提示），伪的主动开口睡着时挡下]")
    raw_note = {"post_type": "notice", "notice_type": "group_recall"}
    cases = (
        ("真人发的（假事件默认）", Ev(AMU, "在吗"), "person"),
        ("aiocqhttp 上 OneBot 给的真消息", AioEv(AMU, "在吗", raw=onebot(AMU, "member")), "person"),
        ("掉线补回重放的真人消息", Ev(AMU, "在吗", extra={"fatfish_catchup": True}), "replay"),
        ("proactive_chat 的 ProactiveMessageEvent（类名带 Proactive）", ProactiveMessageEvent(LW), "proactive"),
        ("message_id 以 proactive 开头", Ev(LW, extra={}), "proactive"),
        ("extras 有 conversa_proactive", Ev(LW, extra={"conversa_proactive": True}), "proactive"),
        ("4.30 别的插件 run_turn（plugin_wakeup）", PluginWakeEv("astrbot"), "proactive"),
        ("4.30 run_turn 带着鱼力max 的标记", PluginWakeEv("astrbot", extra={"agent_metadata": {"fatfish": {"plugin": "x"}}}), "ours"),
        ("4.30 定时任务到点（AgentWakeupEvent source=cron）", WakeEv("astrbot"), "scheduled"),
        ("4.30 后台任务回来（background_task）", BgWakeEv(AMU), "scheduled"),
        ("4.30 子代理交结果（subagent）", SubWakeEv("astrbot"), "scheduled"),
        ("CronMessageEvent（带 cron 字段）", CronMessageEvent("7001", extra={"cron_job": {"id": "j1"}}), "scheduled"),
        ("CronMessageEvent（别的插件拼的、没带 cron 字段）", CronMessageEvent("7001"), "scheduled"),
        ("提醒插件的定时事件（extras 带 reminder_timer_origin）", AioEv(AMU, "喝水", raw={"message": "喝水", "message_type": "group"},
                                                      extra={"reminder_timer_origin": True}), "scheduled"),
        ("aiocqhttp 上 raw_message=None 的合成事件（qq_tools 的私聊唤醒）", AioEv(AMU, "到点了", gid="", raw=None), "synthetic"),
        ("aiocqhttp 上没有 post_type 的 dict（别的插件拼的）", AioEv(AMU, "喝水", raw={"message": "喝水"}), "synthetic"),
        ("QQ 的通知（撤回）", AioEv(AMU, raw=raw_note), "notice"),
    )
    cases[4][1].message_obj.message_id = "proactive:x9"
    for label, ev, want in cases:
        got = M.origin_of(ev)
        check(got == want, f"认来源：{label} → {want}", got)

    async def sleeping(conf=None):
        p, ctx, box = plugin(conf or {})
        rec = sleep_in(p, G1, "group", NIGHT)
        box["t"] = NIGHT + 1200
        return p, ctx, box, rec

    def untouched(p, box, rec):
        return bool(p.holds.live(G1, box["t"])) and not rec["calls"] and rec["n"] == 0 and not events(p, "woke")

    p, ctx, box, rec = await sleeping()
    LOGS.clear()
    e = ProactiveMessageEvent(LW)
    await p.gate(e)  # proactive_chat 自己派发等待钩子
    await drain(p)
    check(e.stopped and untouched(p, box, rec) and not ctx.sent,
          "回退检查：默认档睡着时，主动聊天插件的伪事件（发送人填的是群里最后说话的人）→ 挡下；约束不结束、不记 calls / n、不发提示"
          "（老的：当成有人 @ 它 → 叫醒、主动消息照发，还告诉模型「是老王叫回来的」）", (e.stopped, rec, ctx.sent))
    line = [x for x in LOGS if "别的插件替它主动开口" in x]
    check(len(line) == 1 and "7001" not in line[0] and "老王" not in line[0], "日志一行（对话打码、不写名字）", line)
    e2 = ProactiveMessageEvent(XC)
    await p.gate(e2)
    check(e2.stopped and sum("别的插件替它主动开口" in x for x in LOGS) == 1, "一分钟里再来一次：照样挡，日志不再写")
    e3 = ProactiveMessageEvent(LW)
    await p.on_msg(e3)
    check(e3.no_llm and e3.call_llm and not e3.stopped and untouched(p, box, rec),
          "这种事件走到入口（别的插件交给事件队列的）：只禁止默认链路（不停事件），一样不叫醒、不记")
    e4 = ProactiveMessageEvent(LW, reply="大家晚上好呀")
    await p.on_deco(e4)
    check(e4.get_result() is None and untouched(p, box, rec), "发送前同一个判断：还在路上的伪主动消息不发")
    p, ctx, box, rec = await sleeping()
    e = PluginWakeEv("astrbot", "找个话题聊聊")
    await p.gate(e)
    check(e.stopped and untouched(p, box, rec), "4.30 别的插件 run_turn 想替它开口（只经过等待钩子）：一样挡下、不叫醒")
    p, ctx, box, rec = await sleeping({"wake": {"mode": "hard"}})
    e = ProactiveMessageEvent(LW)
    await p.gate(e)
    await drain(p)
    check(e.stopped and untouched(p, box, rec) and not ctx.sent and not p.holds.d["told"], "硬睡档：伪事件挡下，不给编出来的发送人发系统提示")
    p, ctx, box = plugin({})
    q, _ = p.holds.declare(G1, G1, "group", "quiet", "我少说两句", None, now=NIGHT)
    box["t"] = NIGHT + 60
    e = ProactiveMessageEvent(LW)
    await p.gate(e)
    check(e.stopped and p.holds.live(G1, box["t"]), "它说了「少说两句」：伪主动开口一样挡下")
    p, ctx, box = plugin({})
    p.holds.declare(G1, G1, "group", "ignore", "不理你了", None, who=LW, who_name="老王", now=NIGHT)
    box["t"] = NIGHT + 60
    e = ProactiveMessageEvent(LW)
    await p.gate(e)
    check(not e.stopped, "只是「不理某人」：伪事件不挡（它的发送人是编的，不按人算）")

    p, ctx, box, rec = await sleeping({"hold": {"block_others_proactive": False}})
    e = ProactiveMessageEvent(LW, reply="大家晚上好呀")
    await p.on_msg(e)
    await p.gate(e)
    await p.on_deco(e)
    check(not e.stopped and not e.no_llm and e.get_result() is not None and untouched(p, box, rec),
          "关了 hold.block_others_proactive：伪主动开口照发，但还是不叫醒、不记、约束不结束")

    for label, mk in (
        ("4.30 定时任务到点（AgentWakeupEvent source=cron）", lambda: WakeEv("astrbot", "到点了：提醒阿木开会")),
        ("4.30 后台任务回来（发送人是当初那个人）", lambda: BgWakeEv(AMU, "查好了")),
        ("CronMessageEvent", lambda: CronMessageEvent("7001", "提醒开会")),
        ("提醒插件的定时事件（reminder_timer_origin）", lambda: AioEv(AMU, "喝水", raw={"message": "喝水"}, extra={"reminder_timer_origin": True})),
        ("aiocqhttp 上 raw_message=None 的合成事件", lambda: AioEv(AMU, "到点了", raw=None)),
    ):
        p, ctx, box, rec = await sleeping()
        e = mk()
        await p.on_msg(e)
        await p.gate(e)
        check(not e.stopped and not e.no_llm and untouched(p, box, rec),
              f"回退检查：{label}（AstrBot / 别的插件替用户定的事）→ 放行，不叫醒、不记 calls / n、约束不结束（老的：当成有人找它 → 叫醒）",
              (e.stopped, e.no_llm, rec))
    p, ctx, box, rec = await sleeping({"wake": {"mode": "hard"}})
    e = AioEv(AMU, "到点了", raw=None)
    await p.on_msg(e)
    await p.gate(e)
    await drain(p)
    check(not e.stopped and untouched(p, box, rec) and not ctx.sent, "硬睡档：合成事件放行，也不发系统提示")
    p, ctx, box, rec = await sleeping()
    e = AioEv(AMU, "你真睡了啊", raw=onebot(AMU, "member"))
    await p.on_msg(e)
    await p.gate(e)
    back = (p.holds.d.get("hist") or [{}])[-1]
    check(not e.stopped and not e.no_llm and not p.holds.live(G1, box["t"]) and back.get("how") == "woke" and back.get("by") == "阿木",
          "真人 @ 它（aiocqhttp 上 OneBot 给的消息）：照旧叫醒，记着是阿木", back)

    print("\n[12b promise-01：不是真人发起的那一轮，它说出口的话只认约束（不记到点的事 / 答应）]")
    for label, mk in (
        ("4.30 定时任务那一轮", lambda: WakeEv("astrbot", "到点了：提醒阿木开会", reply=SAY)),
        ("主动聊天插件的伪事件（发送人是最后说话的阿木）", lambda: ProactiveMessageEvent(AMU, reply=SAY)),
        ("aiocqhttp 上的合成事件", lambda: AioEv(AMU, ASK, raw=None, reply=SAY)),
    ):
        p, ctx, box = plugin({}, DAY)
        ctx.reply = items(WAKE)
        await sent(p, mk())
        check(not ctx.prompts and not p.table.pending(),
              f"回退检查：{label}，它说「好 明早8点叫你起床」→ 不记（连抽取都不叫）（老的：记成答应了阿木）", (ctx.prompts, p.table.pending()))
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(WAKE, HOLD_SLEEP, {"type": "promise", "what": "帮他查", "quote": "我先去睡了"})
    await sent(p, WakeEv("astrbot", "到点了", reply=SAY_SLEEP))
    check(len(ctx.prompts) == 1 and not p.table.pending() and not p.table.pending("promise") and p.holds.live(G1, DAY + 1)
          and not events(p, "reject"),
          "定时任务那一轮它说「…叫你起床 我先去睡了」：只认约束（真去睡），到点的事 / 答应不记，也不算「没记上」", (p.table.pending(), events(p)))
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items({"type": "hold", "kind": "ignore", "minutes": None, "quote": "哼 不理你了"})
    await sent(p, ProactiveMessageEvent(AMU, reply="哼 不理你了"))
    check(not p.holds.live(G1, DAY + 1), "伪事件那一轮说「不理你了」：不记（那个「你」是编的发送人）")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(WAKE, HOLD_SLEEP)
    await sent(p, AioEv(AMU, ASK, raw=onebot(AMU, "member"), reply=SAY_SLEEP))
    check(len(p.table.pending()) == 1 and p.holds.live(G1, DAY + 1), "（对照）真人那一轮：叫醒、去睡都照记")
    p, ctx, box = plugin({}, DAY)
    p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
    M.TextPart = _TP
    try:
        req = types.SimpleNamespace(extra_user_content_parts=[], func_tool=None)
        await p.on_req(ProactiveMessageEvent(AMU, "明早8点提醒我"), req)
        txt = "".join(x.text for x in req.extra_user_content_parts)
        check("提醒他交作业" not in txt and "你答应他的" not in txt,
              "伪事件那一轮的临时段：不给「你答应他的…」这类按人的事实（发送人是编的）", txt)
        req = types.SimpleNamespace(extra_user_content_parts=[], func_tool=None)
        await p.on_req(Ev(AMU, "明早8点提醒我"), req)
        txt = "".join(x.text for x in req.extra_user_content_parts)
        check("提醒他交作业" in txt and all(getattr(x, "temp", False) for x in req.extra_user_content_parts), "（对照）真人那一轮照给（临时段）", txt)
    finally:
        M.TextPart = None


class _TP:
    """假的 TextPart（astrbot.core.agent.message）：mark_as_temp 标一下"""

    def __init__(self, text=""):
        self.text, self.temp = text, False

    def mark_as_temp(self):
        self.temp = True
        return self


class AngelCtx(Ctx):
    """装了天使之心：它的工作账本记下「处理中」的那一笔被谁、怎么收的口"""

    def __init__(self):
        super().__init__()
        self.done = []
        led = types.SimpleNamespace(complete_work=lambda chat_id, work_id, status="", result_summary="": self.done.append((chat_id, work_id, status)))
        self.angel = types.SimpleNamespace(activated=True, star_cls=types.SimpleNamespace(angel_context=types.SimpleNamespace(work_ledger=led)))

    def get_registered_star(self, name):
        return self.angel if name == "astrbot_plugin_angel_heart" else None


class GACtx(Ctx):
    """装了群管说了算：may_speak 说现在不行（群管让它安静着）"""

    def __init__(self, verdict=(False, "群管让它安静着")):
        super().__init__()
        self.verdict, self.asked = verdict, []
        host = self

        class GA:
            def may_speak(self, group_id, user_id="", addressed=False, platform_id="", admin=False):
                host.asked.append((str(group_id), str(user_id), addressed))
                return host.verdict

        self.ga = types.SimpleNamespace(activated=True, star_cls=GA())

    def get_registered_star(self, name):
        return self.ga if name == "astrbot_plugin_fatfish_groupadmin" else None


async def entry_gate():
    print("\n[13 入口闸门（统一做法一.5：4.30 追加输入在等待钩子之前就并进正在跑的那一轮）：一条消息只记一次账]")
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    rec = sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e = Ev(AMU, "帮我看看这个")
    await p.on_msg(e)
    await drain(p)
    check(e.no_llm and e.call_llm and not e.stopped and rec["n"] == 1 and len(rec["calls"]) == 1 and len(ctx.sent) == 1,
          "回退检查：硬睡档 @ 它 → 入口就挡（call_llm 设上 = 禁止默认链路，4.30 不会再并进正在跑的那一轮；不停事件），记 1 条、提示一次"
          "（老的：只在等待钩子里挡，4.30 管不到）", (e.no_llm, rec["n"], rec["calls"], ctx.sent))
    await p.gate(e)
    await drain(p)
    check(e.stopped and rec["n"] == 1 and len(rec["calls"]) == 1 and len(ctx.sent) == 1,
          "同一条又来到等待钩子（插件 request_llm 那条路）：照抄入口的结论停下，不重复记 n / calls、不再提示", (rec["n"], rec["calls"], ctx.sent))
    p, ctx, box = plugin({})
    rec = sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e1 = Ev(LW, "今天好冷", directed=False)
    await p.on_msg(e1)
    check(e1.no_llm and not e1.stopped and rec["n"] == 0, "入口时没叫它的这条：先挡（禁止默认链路），不记 n（它本来也不会回）", rec["n"])
    e2 = Ev(XC, "有人吗", directed=False)
    await p.gate(e2)  # AstrBot 自带的主动回复 / 插件 request_llm：只来等待钩子
    check(e2.stopped and rec["n"] == 1, "AstrBot 的主动回复那条路（只来等待钩子，4.29.4 它比入口还早）：照旧挡、记 n（「这期间没回 N 条」照旧）", rec["n"])
    e3 = Ev(LW, "哈哈", directed=False)
    await p.on_msg(e3)
    await p.gate(e3)
    check(e3.stopped and rec["n"] == 2, "入口先挡过、又来到等待钩子：在等待钩子记这一次（一共只记一次）", rec["n"])
    e4 = Ev(XC, "我也觉得", extra={"fatfish_kind": "follow"})
    await p.on_msg(e4)
    check(e4.no_llm and rec["n"] == 2 and p.holds.live(G1, box["t"]), "活人感替它接的话（没人点它名）：入口先挡，不算叫它、不记 n")
    e5 = Ev(AMU, "你真睡了啊")
    await p.on_msg(e5)
    check(not e5.no_llm and e5.get_extra(M.WOKE_KEY) and not p.holds.live(G1, box["t"]) and len(events(p, "woke")) == 1,
          "默认档有人 @ 它：入口就叫醒（这条照常走默认链路）", events(p, "woke"))
    await p.gate(e5)
    check(not e5.stopped and len(events(p, "woke")) == 1, "等待钩子照抄：不挡，也不再记一次「叫回来了」")

    print("\n[13b 指令不算找它：/说到做到 叫醒 在睡眠中不叫醒、不发硬睡提示（指令自己回话）]")
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    rec = sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e = Ev(BOSS, "说到做到 叫醒", extra=cmd_extra())
    await p.on_msg(e)
    await p.gate(e)
    await drain(p)
    check(not e.no_llm and not e.stopped and p.holds.live(G1, box["t"]) and not rec["calls"] and rec["n"] == 0 and not ctx.sent,
          "回退检查：硬睡档管理员发「/说到做到 叫醒」→ 入口不算叫它：不记、不发系统提示、不挡（老的：先被记成叫它、还收到一句系统提示）",
          (e.no_llm, rec, ctx.sent))
    txt = p.cmd_text(e, "叫醒", "")
    check("1 条（去睡 / 少说这类）结束了" in txt and not p.holds.live(G1, box["t"]), "指令自己照常把它叫醒", txt)
    p, ctx, box = plugin({})
    rec = sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e = Ev(AMU, "说到做到", extra=cmd_extra())
    await p.on_msg(e)
    await p.gate(e)
    check(p.holds.live(G1, box["t"]) and not e.stopped and not e.no_llm and not rec["calls"],
          "回退检查：默认档发个指令（/说到做到）→ 不算找它，不把它叫醒（老的：发个指令就叫醒了）")
    e = Ev(AMU, "说到做到", reply="你的提醒：…", extra=cmd_extra())
    await p.on_deco(e)
    check(e.get_result() is not None, "指令的回话（就算走了模型）发送前也不拦")

    print("\n[13c 收尾 handler：入口挡下的那一轮替天使之心收口（只收一次）]")
    p, ctx, box = plugin({}, ctx=AngelCtx())
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e = Ev(LW, "今天好冷", directed=False)
    await p.on_msg(e)
    e.set_extra("angelheart_work_id", "w1")  # 天使之心在 -10 登记「处理中」（比入口晚）
    await p.on_msg_tail(e)
    await p.on_msg_tail(e)
    check(ctx.done == [(G1, "w1", "failed")], "回退检查：入口挡下的那条 → 最后跑的收尾 handler 替天使之心记成结束，只收一次（老的：它要等 300 秒超时）", ctx.done)
    e2 = Ev(AMU, "帮我看看", extra={"angelheart_work_id": "w2"})
    await p.on_msg(e2)
    await p.on_msg_tail(e2)
    check(len(ctx.done) == 1, "没挡的那条（@ 它、叫醒了）：不动天使之心的账")
    e3 = Ev(LW, "今天好冷", directed=False, extra={"angelheart_work_id": "w3"})
    await p.on_msg_tail(e3)
    check(len(ctx.done) == 1, "入口没挡过的：收尾不动")

    print("\n[13d 兄弟插件：群管说了算让它安静时，硬睡档的系统提示也等着（不发）]")
    p, ctx, box = plugin({"wake": {"mode": "hard"}}, ctx=GACtx())
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    LOGS.clear()
    e = Ev(AMU, "帮我看看这个")
    await p.on_msg(e)
    await drain(p)
    check(e.no_llm and not ctx.sent and ctx.asked and ctx.asked[0] == ("7001", AMU, False)
          and any("没发出去（群管让它安静着）" in x for x in LOGS),
          "回退检查：群管说了算说现在不行 → 硬睡档的系统提示不发（问的是被挡的那个人、addressed=False），日志写原因（老的：照发）",
          (ctx.sent, ctx.asked, [x for x in LOGS if "硬睡档" in x]))


G8 = "napcat:GroupMessage:7008"


class Ctx430(Ctx):
    """4.30 的 context（有 agent 属性）：AstrBot 自己按会话过滤钩子，fishkit.hook_allows 直接给 True"""
    agent = object()


async def session_off():
    print("\n[14 会话开关（4.29.4：WebUI「会话管理」在这个会话关了本插件 → 钩子照样来，开头先问 hook_allows）]")
    SP.data[(G8, "session_plugin_config")] = {G8: {"disabled_plugins": [M.PLUGIN_NAME]}}
    try:
        p, ctx, box = plugin({}, DAY)
        sleep_in(p, G8, "group", DAY)
        sleep_in(p, G1, "group", DAY)
        M.TextPart = _TP
        try:
            req = types.SimpleNamespace(extra_user_content_parts=[], func_tool=None)
            await p.on_req(Ev(AMU, "明早8点提醒我", gid="7008"), req)
            check(not req.extra_user_content_parts, "回退检查：这个会话关了本插件 → on_llm_request 不加状态（老的：照加）")
            req = types.SimpleNamespace(extra_user_content_parts=[], func_tool=None)
            await p.on_req(Ev(AMU, "明早8点提醒我"), req)
            check(req.extra_user_content_parts, "（对照）没关的群照加")
        finally:
            M.TextPart = None
        e = Ev(LW, "哈哈", gid="7008", directed=False, reply="笑死")
        await p.on_deco(e)
        check(e.get_result() is not None and M.fk.REPLY_TEXT_KEY not in e._extra, "发送前什么都不做（睡着也不清这条、也不存字）")
        e = Ev(LW, "哈哈", directed=False, reply="笑死")
        await p.on_deco(e)
        check(e.get_result() is None, "（对照）没关的群：睡着时照旧不发")
        ctx.reply = items(WAKE)
        await sent(p, Ev(AMU, ASK, gid="7008", reply=SAY), deco=False)
        await p.on_tool(Ev(AMU, ASK, gid="7008", reply="嗯"), Tool("send_message_to_user"), {"messages": [{"type": "plain", "text": SAY}]},
                        ToolResult("Message sent to session napcat:GroupMessage:7008"))
        await drain(p)
        check(not ctx.prompts and not p.table.pending(), "发完 / 调完工具：不认、不抽（不花钱）", ctx.prompts)
        e = Ev(LW, "有人吗", gid="7008", directed=False)
        await p.gate(e)
        check(not e.stopped and p.holds.live(G8, DAY + 1), "等待钩子：不挡（这个会话里本插件当没装）")
        rec = p.holds.live(G1, DAY + 1)[0]
        e = Ev(LW, "有人吗", directed=False)
        await p.gate(e)
        check(e.stopped and rec["n"] == 1, "（对照）没关的群照挡")
        p, ctx, box = plugin({}, DAY, ctx=Ctx430())
        ctx.reply = items(WAKE)
        await sent(p, Ev(AMU, ASK, gid="7008", reply=SAY))
        check(len(ctx.prompts) == 1, "4.30（context 有 agent）：AstrBot 自己按会话过滤钩子，hook_allows 不查 sp —— 钩子真来了就照常做", ctx.prompts)
        p, ctx, box = plugin({"wake": {"mode": "hard"}}, NIGHT)
        rec = sleep_in(p, G1, "group", NIGHT)
        LOGS.clear()
        await p._tell_held(G1, "group", AMU, "阿*", rec, G8)
        check(not ctx.sent and any("这个会话里插件被关了" in x for x in LOGS),
              "硬睡档的系统提示：发之前问会话开关，这个会话关了本插件 → 不发（日志写人话原因）", [x for x in LOGS if "硬睡档" in x])
    finally:
        SP.data.clear()


# ───────── 11-27 第 6 批：说完「我去睡了」马上生效（promise-05）、被叫醒后没人找接着睡（promise-C2）─────────
class SlowCtx(Ctx):
    """抽取模型：wait = 等 go 才回（「抽取还没回来」）/ boom = 出错 / timeout = 超时 / 别的 = 马上回 reply"""

    def __init__(self, mode="wait"):
        super().__init__()
        self.mode, self.go = mode, asyncio.Event()

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None, contexts=None):
        self.prompts.append(str(prompt))
        if self.mode == "boom":
            raise RuntimeError("模型挂了")
        if self.mode == "timeout":
            raise asyncio.TimeoutError()
        if self.mode == "wait":
            await self.go.wait()
        return Resp(self.reply)


BYE_SLEEP = "好的 我先去睡了 晚安"


async def settle():
    """让后台刚开的抽取跑到「等模型」那一步（不等它回来）"""
    for _ in range(5):
        await asyncio.sleep(0)


async def instant_hold():
    print("\n[15 promise-05：说完「我去睡了」马上就挡（不等后台抽取）；抽取回来再纠正，抽取失败也照算]")
    p, ctx, box = plugin({}, DAY, ctx=SlowCtx())
    ctx.reply = items(HOLD_SLEEP)
    e = Ev(AMU, "我困了", reply=BYE_SLEEP)
    await p.on_deco(e)
    await p.after_sent(e)
    await settle()
    live = p.holds.live(G1, DAY + 1)
    check(len(ctx.prompts) == 1 and len(live) == 1 and live[0].get("provisional") and live[0]["kind"] == "sleep" and live[0]["say"] == "我先去睡了",
          "回退检查：它刚说完「好的 我先去睡了 晚安」、抽取还没回来 → 已经按规则记上了（老的：要等后台抽取跑完，最长 30 秒）", (live, ctx.prompts))
    check(e.get_result() is not None, "说这句的那一条本身照发（发送前那一步在记上之前）")
    e2 = Ev(LW, "今天好冷", directed=False)
    await p.on_msg(e2)
    await p.gate(e2)
    check(e2.no_llm and e2.stopped, "回退检查：抽取还没回来，没叫它的这条：入口就挡、等待钩子停下（老的：照接）")
    e3 = Ev(XC, "哈哈", directed=False, reply="笑死")
    await p.on_deco(e3)
    check(e3.get_result() is None, "还在路上的那条接没叫它的话：不发")
    ev = events(p, "hold")
    check(ev and "规则先认的，等后台再认一遍" in ev[-1]["text"] and "我先去睡了" in ev[-1]["text"] and "7001" not in ev[-1]["text"],
          "「最近发生的」记了一笔（写明是规则先认的；对话打码）", ev[-1:])
    hid, n0 = live[0]["id"], live[0]["n"]
    ctx.go.set()
    await drain(p)
    live = p.holds.live(G1, DAY + 1)
    check(len(live) == 1 and live[0]["id"] == hid and not live[0].get("provisional") and live[0]["n"] == n0 == 1 and len(ctx.prompts) == 1,
          "抽取回来确认了：还是那一条（编号不变、抽取前挡下的 1 条照算进「没回几条」），去掉记号；只抽了一次", live)

    for label, conf, mode, reply in (
        ("抽取出错", {}, "boom", items(HOLD_SLEEP)),
        ("抽取超时", {}, "timeout", items(HOLD_SLEEP)),
        ("抽取的名额（填了 0 = 不调）", {"extract": {"daily_max": 0}}, "now", items(HOLD_SLEEP)),
        ("回答两次都看不懂", {}, "now", "嗯嗯 这句好像是要去睡觉"),
        ("抽取说了要睡、但抄的话对不上（没核对上）", {}, "now", items(dict(HOLD_SLEEP, quote="这句机器人没说过"))),
    ):
        p, ctx, box = plugin(conf, DAY, ctx=SlowCtx(mode))
        ctx.reply = reply
        await sent(p, Ev(AMU, "我困了", reply=BYE_SLEEP))
        e2 = Ev(LW, "今天好冷", directed=False)
        await p.gate(e2)
        live = p.holds.live(G1, DAY + 1)
        check(e2.stopped and len(live) == 1 and live[0].get("provisional"),
              f"回退检查：{label} → 规则先记上的那条留着，照样挡（老的：这句等于没说）", (label, live, ctx.prompts))

    p, ctx, box = plugin({}, DAY)
    ctx.reply = items()
    await sent(p, Ev(AMU, "我困了", reply=BYE_SLEEP))
    e2 = Ev(LW, "今天好冷", directed=False)
    await p.gate(e2)
    ud = events(p, "hold_undo")
    check(not p.holds.live(G1, DAY + 1) and not e2.stopped and ud and "撤掉" in ud[-1]["text"] and "7001" not in ud[-1]["text"]
          and not p.holds.d["hist"], "抽取明确说没有约束 → 撤掉（不进历史），没叫它的照常接；「最近发生的」记一笔", (ud, p.holds.d["hist"]))

    p, ctx, box = plugin({}, NIGHT, ctx=SlowCtx())
    ctx.reply = items({"type": "hold", "kind": "sleep", "minutes": None, "quote": "那我下线了"})
    e = Ev(AMU, "晚安", reply="那我下线了 晚安")
    await p.on_deco(e)
    await p.after_sent(e)
    await settle()
    live = p.holds.live(G1, NIGHT + 1)
    check(len(live) == 1 and live[0]["kind"] == "away" and live[0].get("provisional"), "「那我下线了」：规则先按「离开」记上", live)
    await p.gate(Ev(LW, "今天好冷", directed=False))
    ctx.go.set()
    await drain(p)
    live = p.holds.live(G1, NIGHT + 1)
    check(len(live) == 1 and live[0]["kind"] == "sleep" and ck.dt(live[0]["until"], BJ).hour == 8 and live[0]["n"] == 1 and not live[0].get("provisional"),
          "抽取说是去睡（夜里）：换成它的种类和时长（睡到早上 8 点），挡下的那条照算", live)

    p, ctx, box = plugin({"hold": {"instant": False}}, DAY, ctx=SlowCtx())
    ctx.reply = items(HOLD_SLEEP)
    e = Ev(AMU, "我困了", reply=BYE_SLEEP)
    await p.on_deco(e)
    await p.after_sent(e)
    await settle()
    e2 = Ev(LW, "今天好冷", directed=False)
    await p.gate(e2)
    check(not p.holds.live(G1, DAY + 1) and not e2.stopped and not events(p, "hold"), "关了 hold.instant：抽取回来之前不挡（照老样子）")
    ctx.go.set()
    await drain(p)
    e3 = Ev(LW, "有人吗", directed=False)
    await p.gate(e3)
    live = p.holds.live(G1, DAY + 1)
    check(e3.stopped and len(live) == 1 and not live[0].get("provisional"), "抽取回来以后才记上、才挡（老样子）")

    p, ctx, box = plugin({}, DAY, ctx=SlowCtx())
    ctx.reply = items(HOLD_SLEEP)
    e = WakeEv("astrbot", "到点了：提醒阿木开会", reply="开会时间到啦 我先去睡了")
    await p.on_deco(e)
    await p.after_sent(e)
    await settle()
    check(p.holds.live(G1, DAY + 1) and p.holds.live(G1, DAY + 1)[0].get("provisional"), "不是真人发起的那一轮（定时任务）它自己说「我先去睡了」：一样马上记上")
    ctx.go.set()
    await drain(p)

    p, ctx, box = plugin({}, DAY, ctx=SlowCtx())
    ctx.reply = items(HOLD_SLEEP)
    e = Ev(AMU, "我困了", directed=False, reply="晚安~")  # AstrBot 主动回复那一轮：模型先用工具发了一句，最终回复另一句
    await p.on_tool(e, Tool("send_message_to_user"), {"messages": [{"type": "plain", "text": "我先去睡了"}]},
                    ToolResult("Message sent to session napcat:GroupMessage:7001"))
    await settle()
    check(p.holds.live(G1, DAY + 1), "工具发的「我先去睡了」：马上记上")
    await p.on_deco(e)
    check(e.get_result() is not None, "同一轮里它最后那句（工具发完以后的最终回复）照发：不拦它自己这一轮的话")
    ctx.go.set()
    await drain(p)

    for label, bot in (("「你快去睡吧」", "你快去睡吧 都这么晚了"), ("「要不要我先睡了？」", "要不要我先睡了？"), ("引号里的", "他说「我睡了」")):
        p, ctx, box = plugin({}, DAY, ctx=SlowCtx())
        ctx.reply = items()
        e = Ev(AMU, "嗯", reply=bot)
        await p.on_deco(e)
        await p.after_sent(e)
        await settle()
        check(not p.holds.live(G1, DAY + 1), f"{label}：不马上记（交给抽取）")
        ctx.go.set()
        await drain(p)


async def soft_awake():
    print("\n[16 promise-C2：默认档被叫一次只是临时醒一会儿 —— 醒着期间照常、有人找就往后延、10 分钟没人找接着睡]")
    p, ctx, box = plugin({})
    rec = sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 600
    await p.gate(Ev(LW, "今天好冷", directed=False))
    box["t"] = NIGHT + 1200
    e = Ev(AMU, "帮我看看这个")
    await p.on_msg(e)
    await p.gate(e)
    aw = p.holds.awake(G1, box["t"])
    check(not e.stopped and not e.no_llm and not p.holds.live(G1, box["t"]) and aw and aw["awake_until"] == NIGHT + 1800 and aw["by"] == "阿木",
          "回退检查：夜里有人 @ 它 → 这条照常回、记了一条「临时醒着」（10 分钟）（老的：这一晚的睡觉整段作废）", aw)
    M.TextPart = _TP
    try:
        req = types.SimpleNamespace(extra_user_content_parts=[], func_tool=None)
        await p.on_req(e, req)
        txt = "".join(x.text for x in req.extra_user_content_parts)
        check("你刚回来" in txt and "是「阿木」叫回来的" in txt and "临时醒着" in txt and "插件接着替你睡" in txt and "再过 10 分钟" in txt,
              "这一轮的状态：「你刚回来…是阿木叫回来的」照旧，多一行临时醒着（再过 10 分钟没人找插件接着替它睡）", txt)
    finally:
        M.TextPart = None
    box["t"] = NIGHT + 1500
    e2 = Ev(LW, "今天好冷", directed=False, reply="是啊")
    await p.on_msg(e2)
    await p.gate(e2)
    await p.on_deco(e2)
    check(not e2.stopped and not e2.no_llm and e2.get_result() is not None and aw["awake_until"] == NIGHT + 1800,
          "临时醒着期间：没叫它的也照常接（不挡、发送前不拦），也不往后延")
    e3 = Ev(XC, "你还在吗")
    await p.on_msg(e3)
    await p.gate(e3)
    check(not e3.stopped and aw["awake_until"] == NIGHT + 1500 + 600, "又有人 @ 它：往后延到现在 + 10 分钟（入口、等待钩子都来也只算一次）", aw)
    box["t"] = NIGHT + 1560
    for x in (Ev(XC, "说到做到", extra=cmd_extra()), Ev(XC, "我也觉得", extra={"fatfish_kind": "follow"}), WakeEv("astrbot", "到点了")):
        await p.on_msg(x)
        await p.gate(x)
    check(aw["awake_until"] == NIGHT + 2100, "指令、活人感替它接的、定时任务那一轮：都不算找它，不往后延", aw)
    box["t"] = NIGHT + 2100 + 30
    await p.runner.round()
    live = p.holds.live(G1, box["t"])
    hv = events(p, "hold")
    check(len(live) == 1 and live[0]["id"] == rec["id"] and live[0]["until"] == rec["until"] and p.holds.awake(G1, box["t"]) is None
          and hv and "被叫醒后 10 分钟没人找，接着睡" in hv[-1]["text"] and "7001" not in hv[-1]["text"],
          "回退检查：10 分钟没人找 → 后台那一圈让它接着睡（同一个编号、原来的点；记一笔）（老的：醒了就一直醒着，主动回复 / 活人感照样冒泡）", (live, hv[-1:]))
    e4 = Ev(LW, "人呢", directed=False)
    await p.on_msg(e4)
    await p.gate(e4)
    check(e4.stopped and e4.no_llm, "接着睡以后：没叫它的又挡下")
    e5 = Ev(XC, "醒醒")
    await p.gate(e5)
    check(not e5.stopped and p.holds.awake(G1, box["t"]) and p.holds.awake(G1, box["t"])["wakes"] == 2, "又有人找：再醒一会儿")
    txt = p.cmd_text(Ev(BOSS, "说到做到 叫醒", extra=cmd_extra()), "叫醒", "")
    check("1 条（去睡 / 少说这类）结束了" in txt and "不会再接着睡" in txt and p.holds.awake(G1, box["t"]) is None, "管理员「/说到做到 叫醒」：临时醒着的那条彻底结束（不再接着睡）", txt)
    box["t"] += 3600
    await p.runner.round()
    check(not p.holds.live(G1, box["t"]), "叫醒以后：到点也不再接着睡")

    p, ctx, box = plugin({"wake": {"soft_awake_min": 0}})
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    await p.gate(Ev(AMU, "帮我看看这个"))
    box["t"] = NIGHT + 7200
    await p.runner.round()
    e = Ev(LW, "今天好冷", directed=False)
    await p.gate(e)
    check(p.holds.awake(G1, NIGHT + 1300) is None and not p.holds.live(G1, box["t"]) and not e.stopped,
          "wake.soft_awake_min 填 0：叫醒一次整段结束（老样子），之后一直照常接")
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    for t in ("醒醒", "快醒醒"):
        await p.gate(Ev(BOSS, t))
    await drain(p)
    check(not p.holds.live(G1, box["t"]) and not p.holds.d["awake"], "硬睡档（管理员 @ 两次叫醒）：彻底结束，没有临时醒着")
    p, ctx, box = plugin({})
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    await p.gate(Ev(AMU, "帮我看看这个"))
    snap = p.snapshot()
    aws = snap["holds"].get("awake") or []
    check(len(aws) == 1 and aws[0]["text"] == "临时醒着，还剩 10 分钟" and aws[0]["by"] == "阿*" and "7001" not in json.dumps(aws, ensure_ascii=False),
          "面板 snapshot：holds.awake 里有「临时醒着，还剩 x 分钟」（打码：谁叫的只留第一个字、对话是编号）", aws)
    p.save(force=True)
    saved = json.loads(p.store.path.read_text(encoding="utf-8"))
    check(M.Holds(saved["holds"], BJ).awake(G1, NIGHT + 1300) is not None, "落盘了：重新读存档（重启），临时醒着还在")

    print("\n[第 7 批 promise-09：QQ 风控 —— 硬睡档那句系统提示也停；发的时候被风控拦了也记一次；状态落盘]")
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    p.circuit.hit("napcat", box["t"] - 30)
    p.circuit.hit("napcat", box["t"] - 20)
    LOGS.clear()
    e = Ev(AMU, "帮我看看这个")
    await p.gate(e)
    await drain(p)
    check(e.stopped and not ctx.sent and any("没发出去" in x and "风控" in x for x in LOGS),
          "回退检查：号被 QQ 风控、主动发送暂停着 → 照样挡，但那句系统提示不发（以前照发、往风控上撞）", (ctx.sent, LOGS[-2:]))
    p, ctx, box = plugin({"wake": {"mode": "hard"}})
    sleep_in(p, G1, "group", NIGHT)

    async def risk_send(umo, chain):
        raise RuntimeError("<ActionFailed status='failed', retcode=1200, data=None, message='EventChecker Failed: sendMsg', wording='EventChecker Failed'>")

    ctx.send_message = risk_send
    box["t"] = NIGHT + 1200
    for who_ in (AMU, XC):
        await p.gate(Ev(who_, "在吗"))
        await drain(p)
    cu = p.circuit.until("napcat", box["t"])
    check(cu > box["t"] and p.snapshot()["risk"] and p.snapshot()["risk"][0]["until"] == int(cu) and p.snapshot()["send_fail"].get("risk") == 2,
          "两个人的系统提示都被风控拦了 → 整号暂停（面板 snapshot 的 risk 里看得到，发送失败风控记 2 次）", p.snapshot().get("risk"))
    p.save(force=True)
    p2 = M.FatfishPromise(Ctx(), {})
    p2.store = p.store.__class__(p.store.path)
    p2.circuit = M.Circuit(p2.store.data["stats"], 120)
    check(p2.circuit.until("napcat", box["t"]) == cu, "落盘了：重新读存档，风控暂停还在")
    p3, _, box3 = plugin({"tasks": {"risk_pause_min": 0}})
    check(p3.circuit.pause_min == 0 and plugin({"tasks": {"risk_pause_min": 3}})[0].circuit.pause_min == 10
          and plugin({})[0].circuit.pause_min == 120, "risk_pause_min：默认 120；填 0 = 不暂停；太小夹到 10")
    t, _ = p3.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他喝水", NIGHT + 60, now=NIGHT, repeat="interval", every=30)
    check(t is None, "群里每 30 分钟：不记（群里至少 60 分钟）")
    p4, _, _ = plugin({"tasks": {"min_interval_min": 5, "interval_night_skip": False}, "hold": {"night_from": 22, "wake_hour": 7}})
    check(p4.table.c["min_interval_min"] == 15 and p4.table.c["interval_night_skip"] is False and p4.table.c["night_from"] == 22
          and p4.table.c["wake_hour"] == 7, "配置传给表：最短间隔夹到 15、夜里顺延的开关、夜里跟约束那组同一个口径", p4.table.c)


RAW_IDS = re.compile(r"(?<!\d)(?:7001|7002|7008|10001|20002|30003|90009)(?!\d)")


def leaked(s):
    s = str(s)
    return RAW_IDS.findall(s) + [n for n in ("阿木", "小橙", "老王") if n in s]


async def doctor_cmd():
    print("\n[17 第 8 批 体检：/说到做到 体检（只读）、谁能看、同一个群 30 秒一次、第一行汇总只给有权看的人、本人看得到「最近没记上的」、开机日志只有问题行]")
    p, ctx, box = plugin({}, DAY)
    conf_before = json.dumps(p.config, ensure_ascii=False, sort_keys=True)

    async def say(e, op="体检"):
        outs = [x async for x in p.cmd(e, op, "", "")]
        return outs[0][1] if outs else ""

    txt = await say(Ev(BOSS))
    check(txt.startswith("鱼力max · 说到做到 v") and "体检（AstrBot" in txt and "只读，没改任何设置" in txt
          and ("【" in txt or txt.splitlines()[0].endswith("：正常")) and "项正常" in txt,
          "AstrBot 管理员在群里发「/说到做到 体检」：回体检（头一行一句话状态、要处理 / 建议一条条、提示和正常只数个数、最后说只读）", txt[:300])
    check(not ctx.prompts and not ctx.sent and json.dumps(p.config, ensure_ascii=False, sort_keys=True) == conf_before,
          "体检不叫模型、不发别的消息、不改配置")
    check(not leaked(txt) and len(re.findall(r"^【(?:要处理|建议)】", txt, re.M)) <= 6 and not re.search(r"^【正常】", txt, re.M)
          and len(re.findall(r"^【提示】", txt, re.M)) <= 2,
          "群里的回话打码（没有测试号码），要处理 / 建议最多列 6 条，提示最多列最要紧的 2 条（十一.2），正常不一条条列", leaked(txt))
    tail = (["只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。", "面板：WebUI 左侧「扩展功能」→「说到做到面板」（最上面点开「体检明细」）"]
            if p._web_ok else ["只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。"])  # 这个假 AstrBot 没有面板接口：不叫人去面板看
    check("（新手先做）" in txt and txt.splitlines()[-len(tail):] == tail,
          "（十一.2）群里的体检：列出「新手先做」的提示；最后说要改请 AstrBot 管理员在 WebUI 里改（有面板时再一行写面板在哪）", txt[-300:])
    box["t"] = DAY + 10
    e2 = Ev(BOSS)
    outs = [x async for x in p.cmd(e2, "体检", "", "")]
    check(not outs and e2.no_llm, "同一个群 30 秒内再发：不回（也不让 AstrBot 拿这条去叫模型）", outs)
    check((await say(Ev(BOSS, gid="7002"))).startswith("鱼力max"), "别的群不受这个群的节流影响")
    box["t"] = DAY + 31
    check((await say(Ev(BOSS))).startswith("鱼力max"), "过了 30 秒：又回了")
    box["t"] = DAY + 100
    check((await say(Ev(LW, raw=onebot(LW, "owner")))).startswith("鱼力max"), "本群群主（QQ 给的 role=owner）：能看")
    box["t"] = DAY + 200
    check(await say(Ev(XC, raw=onebot(XC, "member"))) == M.DOCTOR_DENY == "体检只给群主、群管理员和 AstrBot 管理员看。",
          "普通群友：回一句「体检只给群主、群管理员和 AstrBot 管理员看」")
    box["t"] = DAY + 300
    check(await say(Ev(AMU, raw=onebot(AMU, "member", card="群主"), name="群主")) == M.DOCTOR_DENY,
          "防冒充：群名片叫「群主」、role=member → 照样不给看")
    box["t"] = DAY + 340
    check(await say(Ev(AMU, raw={"sender": {"user_id": int(AMU), "role": "owner"}})) == M.DOCTOR_DENY,
          "别的插件拼的假事件（没有 post_type）写 role=owner：不算群主")
    e3 = Ev(XC, raw=onebot(XC, "member"))
    check(await say(e3) == "" and e3.no_llm, "同一个群 30 秒里拒过一次：再发不回（不刷屏）")
    box["t"] = DAY + 400
    priv = await say(Ev(AMU, gid=""))
    check(priv.startswith(M.DOCTOR_DENY) and "管理员 ID" in priv and "面板最上面那句话" in priv and not leaked(priv),
          "私聊里没有群身份：普通人看不了；（11-27 复查 7）后面补一句怎么才能看（QQ 号加进「管理员 ID」，或者看面板最上面那句话）", priv)
    pg, ctxg, boxg = plugin({"basic": {"group_admin_rights": False}}, DAY)
    outs = [x async for x in pg.cmd(Ev(LW, raw=onebot(LW, "admin")), "体检", "", "")]
    check(outs and outs[0][1] == M.DOCTOR_DENY, "关了「群主 / 群管理员能在本群管事」：群管理员也看不了", outs)
    for op in ("自检", "doctor"):
        outs = [x async for x in plugin({}, DAY)[0].cmd(Ev(BOSS, gid=""), op, "", "")]
        check(outs and outs[0][1].startswith("鱼力max"), f"「/说到做到 {op}」也是体检", outs[:1])

    print("  -- 只看全局的 + 本群的（群里）；AstrBot 管理员私聊看全部 --")
    SP.data[(G8, "session_plugin_config")] = {G8: {"disabled_plugins": [M.PLUGIN_NAME]}}
    try:
        p, ctx, box = plugin({}, DAY)
        p.table.add_task(G8, G8, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
        p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他喝水", DAY + 7200, now=DAY)
        w8 = p.masker.where(G8)
        txt = await say(Ev(LW, raw=onebot(LW, "admin")))
        check(txt.startswith("鱼力max") and w8 not in txt, "本群（7001）的群管理员：看不到别的群（7008）会话关了本插件那一条", txt)
        txt = await say(Ev(LW, gid="7008", raw=onebot(LW, "admin", gid="7008")))
        check(f"{w8} 这个会话里发不了" in txt, "那个群（7008）自己的群管理员：看得到", txt)
        txt = await say(Ev(BOSS, gid=""))
        check(f"{w8} 这个会话里发不了" in txt and not leaked(txt), "AstrBot 管理员私聊：全部都看得到（打码）", txt)
        r = await p.web_doctor()
        data = r.get("data") or {}
        check(r["status"] == "ok" and data.get("items") and set(data.get("summary") or {}) == {"error", "warn", "info", "ok", "skip"}
              and isinstance(data.get("headline"), str) and data["headline"] and isinstance(data.get("peers"), dict)
              and "faq" not in data and "yields" not in data and not leaked(json.dumps(data, ensure_ascii=False)),
              "面板接口 doctor（十.2）：体检结构 + headline（一句话状态）+ peers（同类插件）；不再带整张常见问题表和同类插件表；打码",
              {k: data.get(k) for k in ("summary", "headline", "version")})
        sd = p.snapshot()["doctor"]
        check(sd and {k: sd[k] for k in data["summary"]} == data["summary"] and sd["headline"] == data["headline"],
              "state 里顺带上次体检的汇总和一句话状态（跟 doctor 接口一样）", sd)
    finally:
        SP.data.clear()

    print("  -- 不归它管的群 --")
    p, ctx, box = plugin({"basic": {"groups": ["7002"]}}, DAY)
    txt = await say(Ev(BOSS))
    check("不归说到做到管" in txt and "【建议】" in txt, "AstrBot 管理员在不归它管的群里发：照样回，多一条「这个群不归说到做到管」（建议）", txt[:300])
    e = Ev(LW, raw=onebot(LW, "owner"))
    outs = [x async for x in p.cmd(e, "体检", "", "")]
    check(not outs and e.no_llm, "不归它管的群：群主发也不回（promise-23①：这里什么都不列）", outs)

    print("  -- 「/说到做到」第一行的体检汇总：只给有权看体检的人 --")
    p, ctx, box = plugin({}, DAY)
    p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", DAY + 3600, now=DAY)
    txt = await say(Ev(BOSS), "")
    l0 = txt.splitlines()[0]
    check(l0.startswith("体检：") and (l0 == "体检：正常" or re.fullmatch(r"体检：有 \d+ (?:件事要处理(?:、\d+ 条建议)?|条建议)（发 /说到做到 体检 看）", l0))
          and "这个群" not in l0,
          "AstrBot 管理员发「/说到做到」：第一行「体检：正常」或「体检：有 N 件事要处理、N 条建议（发 /说到做到 体检 看）」（fishkit.check_status_line）", txt[:200])
    txt = await say(Ev(LW, raw=onebot(LW, "admin")), "")
    check(txt.startswith("体检："), "本群群管理员：也有这一行", txt[:80])
    txt = await say(Ev(AMU), "")
    check(not txt.startswith("体检") and "体检" not in txt.splitlines()[0] and "提醒他交作业" in txt,
          "普通人看自己的事：不加（免得打扰）", txt)
    txt = await say(Ev(AMU, raw=onebot(AMU, "member", card="群主"), name="群主"), "")
    check("体检" not in txt.splitlines()[0], "名片叫「群主」的普通群友：也不加")
    p2, _, _ = plugin({"basic": {"enabled": False}}, DAY)
    outs = [x async for x in p2.cmd(Ev(BOSS), "", "", "")]
    check(outs and outs[0][1].startswith("说到做到关着（「开启 鱼力max · 说到做到」没开）：什么都不做。")
          and "插件卡片上的齿轮 →「总开关和范围」→「开启 鱼力max · 说到做到」（先打开这一组的「显示高级项」）" in outs[0][1]
          and not outs[0][1].startswith("体检"),
          "总开关关着：回一句，写清是哪一项、在哪改（fishkit 的位置表；排查表 14），不加体检汇总", outs)
    outs = [x async for x in p2.cmd(Ev(BOSS), "体检", "", "")]
    check(outs and "「开启 鱼力max · 说到做到」关着" in outs[0][1], "总开关关着也能体检（第一条就说「开启 鱼力max · 说到做到」关着）", outs[:1])

    print("  -- （promise-13）本人看得到自己最近哪件没记上、为什么 --")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(dict(WAKE, when="下下下个月某天", quote="几分钟后叫你起床"))
    await sent(p, Ev(AMU, "过会儿叫我起床", reply="好 几分钟后叫你起床"))
    rj = events(p, "reject")
    check(rj and rj[-1].get("say") == "好 几分钟后叫你起床" and rj[-1].get("cat") == "when", "没记上的事件多带一份 say（机器人那句的前 20 个字，打过码）", rj[-1:])
    txt = p.cmd_text(Ev(AMU), "", "")
    check("最近没记上的：今天 15:00「好 几分钟后叫你起床」（时间没看懂）" in txt and not leaked(txt.replace("阿*", "")),
          "回退检查：阿木发「/说到做到」→ 多一行「最近没记上的：今天 15:00「…」（时间没看懂）」（老的：只能去翻日志）", txt)
    check("最近没记上" not in p.cmd_text(Ev(XC), "", ""), "小橙（别人）：看不到阿木的")
    check("最近没记上" not in p.cmd_text(Ev(AMU, gid="7002"), "", "") and "最近没记上" not in p.cmd_text(Ev(AMU, gid=""), "", ""),
          "阿木在别的群、私聊里：看不到这个群的（只列他自己在这个对话里的）")
    check("最近没记上" not in p.cmd_text(Ev(AMU), "全部", "") and "最近没记上" not in p.cmd_text(Ev(BOSS), "全部", ""), "别的指令不加这一行")
    box["t"] = DAY + 4 * 86400
    check("最近没记上" not in p.cmd_text(Ev(AMU), "", ""), "三天以前的不列")
    p, ctx, box = plugin({"tasks": {"max_pending": 1}}, DAY)
    p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒他喝水", DAY + 7200, now=DAY)
    ctx.reply = items(WAKE)
    await sent(p, Ev(AMU, ASK, reply=SAY))
    txt = p.cmd_text(Ev(AMU), "", "")
    check("最近没记上的：" in txt and "已满" in txt and "提醒他喝水" in txt, "挂满了记不上：写「已满：同时挂着的件数到上限了」", txt)
    res = await p.doctor(force=True)
    full = [x for x in res["items"] if x["id"] == "promise.rejects.full"]
    check(full and full[0]["status"] == "info" and "已满（1 条）" in full[0]["title"] and full[0]["ref"] == "plugin:tasks.max_pending",
          "体检里也按原因分了类（已满 1 条：提示，照设定在走；指向「每人同时最多挂几件」）", full)

    print("  -- 开机日志只有问题行（initialize 一遍；平台加载后再一遍，重复的不再写）--")
    p, ctx, box = plugin({"extract": {"daily_max": 0}, "tasks": {"speak_daily_max": 0}}, DAY)  # 两处上限填了 0：两条建议
    LOGS.clear()
    await p.initialize()
    res = p._doc
    probs = [x for x in res["items"] if x["status"] in ("error", "warn")]
    quiet = [x["title"] for x in res["items"] if x["status"] in ("ok", "info")]
    lines = [x for x in LOGS if "体检" in x]
    check(len(probs) >= 2 and len(lines) == len(probs) + 1 and "[说到做到] 体检（开机）：有 " in lines[-1] and "看明细" in lines[-1],
          f"initialize：要处理 / 建议 {len(probs)} 行 + 一行汇总（fishkit.check_log）", lines)
    check(not any(t in x for x in lines[:-1] for t in quiet) and all(x.startswith("WARN") and "体检【建议】" in x for x in lines[:-1]),
          "提示、正常的一条都不写成行（十.1：提示不写成警告）；要处理 / 建议打警告级", lines)
    check(not leaked("\n".join(LOGS)), "日志里没有测试号码、名字")
    LOGS.clear()
    p.boot_delay = 0
    await p.on_platform_loaded()
    await p.on_platform_loaded()  # 一个平台来一次：连着来两次只跑最后那一次
    await drain(p)
    lines = [x for x in LOGS if "体检" in x]
    check(len(lines) == 1 and "体检（平台加载完）：" in lines[0], "平台加载后（on_platform_loaded）再查一遍：同样的问题不再写，只写一行汇总", lines)
    p2, _, _ = plugin({}, DAY)
    LOGS.clear()
    await p2.initialize()
    lines = [x for x in LOGS if "体检" in x]
    check(len(lines) == 1 and "体检（开机）：正常" in lines[0] and "条提示" in lines[0] and not any(x.startswith("WARN") for x in lines),
          "默认配置（没另选模型、AstrBot 定时任务开着……）：开机日志只有一行汇总「正常；另有 N 条提示」，一条警告都不写", lines)
    await p2.terminate()
    await p.terminate()


# ───────── 11-27 复查：发送前先存字的优先级、流式收尾、4.30 追加输入、Conversa、天使之心的收口文字、老用户留空的时区 ─────────
class AngelSumCtx(Ctx):
    """装了天使之心：记下收口时写进它工作账本的 result_summary（它会拼进给秘书 / 主脑看的提示）"""

    def __init__(self):
        super().__init__()
        self.done = []
        led = types.SimpleNamespace(complete_work=lambda chat_id, work_id, status="", result_summary="": self.done.append((work_id, result_summary)))
        self.angel = types.SimpleNamespace(activated=True, star_cls=types.SimpleNamespace(angel_context=types.SimpleNamespace(work_ledger=led)))

    def get_registered_star(self, name):
        return self.angel if name == "astrbot_plugin_angel_heart" else None


async def review_fixes():
    print("\n[20 （复查 14）发送前先存字放在高优先级：分段 / TTS 插件改链以后，-1000 那一步不再拿截短的链盖掉整段]")
    p, ctx, box = plugin({}, DAY)
    ctx.reply = items(WAKE)
    whole = SAY + "。另外这件事我记下了，明早见"
    e = Ev(AMU, ASK, reply=whole)
    await p.on_deco_early(e)
    e._res.chain = [Plain("另外这件事我记下了，明早见")]  # 分段插件：前几段自己 event.send 发走，链里只留最后一段
    await p.on_deco(e)
    await p.after_sent(e)
    await drain(p)
    check(len(p.table.pending()) == 1 and ctx.prompts and SAY in ctx.prompts[0],
          "回退检查：高优先级那一步存的是整段，-1000 那一步不再存（复查：以前在 -1000 存，分段插件截短以后只剩最后一段，「明早 8 点叫你」漏了）",
          (p.table.pending(), ctx.prompts[:1]))
    check(M.SNAP_PRIORITY > 99999 and M.DECO_PRIORITY < 0 and M.SNAP_PRIORITY < M.GATE_PRIORITY,
          "优先级：存字 / 判发不发排在分段 / TTS / 表情包插件前面，拿掉表情包排在它们后面")
    p, ctx, box = plugin({}, NIGHT, ctx=AngelSumCtx())
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 5
    e = Ev(LW, "哈哈哈", directed=False, reply="笑死", extra={"angelheart_work_id": "w1"})
    await p.on_deco_early(e)
    check(e.get_result() is None and ctx.done == [("w1", "已拦下")],
          "还在路上的这条（接没叫它的话）：高优先级那一步就清掉（分段插件拿不到链，前几段也发不出去）；"
          "（复查 18）替天使之心收口写的是固定的「已拦下」，不写插件名和原因（它会拼进给主脑看的提示）", ctx.done)
    await p.on_deco(e)
    check(len(ctx.done) == 1, "-1000 那一步看到结果已经清了：什么都不做（不再收一次口）")

    print("\n[21 （复查 17）流式这一轮的收尾结果：字早就发出去了 —— 不当成「这条不发」]")
    p, ctx, box = plugin({}, NIGHT, ctx=AngelSumCtx())
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 5
    e = Ev(LW, "哈哈哈", directed=False, reply="笑死", extra={"angelheart_work_id": "w2"})
    e._res.result_content_type = _RCT.STREAMING_FINISH
    LOGS.clear()
    await p.on_deco_early(e)
    await p.on_deco(e)
    check(e.get_result() is not None and not ctx.done and not any("还在路上的这条回复不发了" in x for x in LOGS),
          "回退检查：STREAMING_FINISH 碰上约束 → 不清结果、不替天使之心记成「拦下」、不打「不发了」那行（复查：以前三样都做了，可那句早就发出去了）",
          (ctx.done, [x for x in LOGS if "不发了" in x]))
    check(fk_extra(e, "fishkit_reply_text") == "笑死", "流式的照样把字存下（发完那一步 / 抽取用）")

    print("\n[22 （复查 15）4.30：入口挡下的这条另设 agent_stop_requested（自带的主动回复、别的插件 request_llm 那条路也不被并进去）]")
    p, ctx, box = plugin({}, NIGHT, ctx=Ctx430())
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e1 = Ev(LW, "今天好冷", directed=False)
    await p.on_msg(e1)
    e2 = ProactiveMessageEvent(LW)
    await p.on_msg(e2)
    e3 = PluginWakeEv("astrbot", "找个话题聊聊")
    await p.on_msg(e3)
    check(e1.no_llm and e1.get_extra(M.STOP_KEY) is True and e2.no_llm and e2.get_extra(M.STOP_KEY) is True,
          "回退检查：挡下的真人消息、伪主动消息：should_call_llm + agent_stop_requested（复查：以前只禁止默认链路，request_llm 那条照样被并进去）",
          (e1.get_extra(M.STOP_KEY), e2.get_extra(M.STOP_KEY)))
    check(e3.get_extra(M.STOP_KEY) is None, "4.30 别的插件 run_turn 的唤醒事件：不设（唤醒事件会因为 stop signal 直接 CancelledError）")
    await p.gate(e1)
    check(e1.stopped, "设了以后照常走到等待钩子（自带的主动回复 request_llm 那条路）：在那儿停下")
    e4 = Ev(AMU, "你真睡了啊")
    await p.on_msg(e4)
    check(not e4.no_llm and e4.get_extra(M.STOP_KEY) is None, "叫醒它的那条（不挡）：不设")
    p, ctx, box = plugin({}, NIGHT)
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    e5 = Ev(LW, "今天好冷", directed=False)
    await p.on_msg(e5)
    check(e5.no_llm and e5.get_extra(M.STOP_KEY) is None, "4.29.4（没有 context.agent）：不设（它只看正在跑的那个事件上的这个键）")
    check(M.GATE_PRIORITY == sys.maxsize - 1, "入口闸门排在 AstrBot 自带的主动回复（max - 2）前面")

    print("\n[23 （复查 13）4.30：别人的话被并进了这一轮 → 这一轮只认会话级的约束，到点的事 / 答应 / 不理某人不记]")
    for label, mk_ctx, captured, want_task in (
        ("4.30、小橙的话被并进来了", Ctx430, True, 0),
        ("4.30、小橙也说了话但没被并进来（对照）", Ctx430, False, 1),
        ("4.29.4（只并同一个人的，对照）", Ctx, True, 1),
    ):
        p, ctx, box = plugin({}, DAY, ctx=mk_ctx())
        ctx.reply = items(WAKE, HOLD_SLEEP)
        ea = Ev(AMU, ASK, reply=SAY_SLEEP)
        await p.on_msg(ea)
        eb = Ev(XC, "那我呢，明早也叫我")
        await p.on_msg(eb)
        if captured:
            eb.set_extra("_follow_up_captured", {"target_run_id": "turn-1"})  # AstrBot 把小橙这条并进了阿木那一轮
        LOGS.clear()
        await sent(p, ea)
        skips = events(p, "skip")
        check(len(p.table.pending()) == want_task and p.holds.live(G1, DAY + 1)
              and (bool(skips) and skips[-1].get("cat") == "mixed") == (not want_task),
              f"{label}：到点的事记了 {want_task} 件，它说的「我先去睡了」照记" + ("；记一条「混进了别人的话」（skip / mixed）" if not want_task else ""),
              (p.table.pending(), skips[-1:]))
        if not want_task:
            check(any("混进了别人的" in x for x in LOGS) and not leaked(json.dumps(skips, ensure_ascii=False)) and "小橙" not in "\n".join(LOGS),
                  "日志写一行原因；那条事件里没有测试号码、名字", [x for x in LOGS if "混进" in x])
            txt = p.cmd_text(Ev(AMU), "", "")
            check("混进了别人的话" in txt, "本人发「/说到做到」看得到这一条为什么没记上", txt)

    print("\n[24 （复查 16）Conversa 这类自己跑一轮、只派发「回话请求」钩子的：睡着时在这儿停下（省下它叫模型的钱）]")
    p, ctx, box = plugin({}, NIGHT, ctx=AngelSumCtx())
    sleep_in(p, G1, "group", NIGHT)
    box["t"] = NIGHT + 1200
    M.TextPart = _TP
    try:
        e = CronMessageEvent(LW, "请自然地延续对话", extra={"conversa_proactive": True, "angelheart_work_id": "w3"})
        req = types.SimpleNamespace(extra_user_content_parts=[], func_tool=None)
        LOGS.clear()
        await p.on_req(e, req)
        check(e.stopped and not req.extra_user_content_parts and ctx.done == [("w3", "已拦下")] and p.holds.live(G1, box["t"])
              and any("别的插件替它主动开口" in x for x in LOGS),
              "回退检查：睡着时 Conversa 的那一轮（CronMessageEvent + conversa_proactive）在回话请求就停下、替天使之心收口、约束照旧"
              "（复查：以前只注入状态不停，它照样叫模型、用工具发出去）", (e.stopped, ctx.done))
        p2, ctx2, box2 = plugin({}, NIGHT)
        e = CronMessageEvent(LW, "请自然地延续对话", extra={"conversa_proactive": True})
        req = types.SimpleNamespace(extra_user_content_parts=[], func_tool=None)
        await p2.on_req(e, req)
        check(not e.stopped, "没有约束的时候：不停（照旧只给事实）")
        p3, ctx3, box3 = plugin({"hold": {"block_others_proactive": False}}, NIGHT)
        sleep_in(p3, G1, "group", NIGHT)
        box3["t"] = NIGHT + 1200
        e = CronMessageEvent(LW, "请自然地延续对话", extra={"conversa_proactive": True})
        await p3.on_req(e, types.SimpleNamespace(extra_user_content_parts=[], func_tool=None))
        check(not e.stopped, "关了「睡着 / 少说时，别的插件替它主动开口也挡下」：不停")
    finally:
        M.TextPart = None

    print("\n[25 （复查 5）老用户升级前把 basic.tz 清空了（以前 = 跟服务器）：照旧跟服务器；填了值以后按新的意思]")
    real = M.StarTools

    def with_dir(dd):
        M.StarTools = types.SimpleNamespace(get_data_dir=lambda name: dd)

    try:
        old = {"schema": 1, "table": {"tasks": [], "seq": 3}, "holds": {"holds": [], "hist": []}, "events": [], "stats": {}}
        dd = TMP / "old_install"
        dd.mkdir(parents=True, exist_ok=True)
        (dd / "promise.json").write_text(json.dumps(old), encoding="utf-8")
        with_dir(dd)
        conf = {"basic": {"tz": ""}}
        pz = M.FatfishPromise(TzCtx("Asia/Tokyo"), conf)
        check(pz._tz_from == "legacy" and pz.tz_label == "服务器时间" and pz.store.data["stats"].get(M.TZ_LEGACY_KEY) is True,
              "回退检查：老存档（没有账本那一节）+ basic.tz 是空的 → 照老版本的意思跟服务器（复查：以前悄悄改成跟 AstrBot，提醒整体挪几个小时）",
              (pz._tz_from, pz.tz_label))
        pz.save(force=True)
        pz2 = M.FatfishPromise(TzCtx("Asia/Tokyo"), conf)
        check(pz2._tz_from == "legacy", "重启以后还是（认一次记在存档里，不再猜）")
        conf["basic"]["tz"] = "Asia/Tokyo"
        pz2.reload_conf()
        check(pz2._tz_from == "plugin" and pz2.store.data["stats"].get(M.TZ_LEGACY_KEY) is False, "他填了值：按填的算，老的那个意思清掉")
        conf["basic"]["tz"] = ""
        pz2.reload_conf()
        check(pz2._tz_from == "astrbot" and pz2.tz_label == "Asia/Tokyo", "再清空：就是新的意思（跟 AstrBot）")
        conf["basic"]["tz"] = "local"
        pz2.reload_conf()
        check(pz2._tz_from == "server" and pz2.tz_label == "服务器时间", "填 local：跟服务器的时间（想要老行为的人填回去）")
        dd2 = TMP / "old_install_2"
        dd2.mkdir(parents=True, exist_ok=True)
        (dd2 / "promise.json").write_text(json.dumps(old), encoding="utf-8")
        with_dir(dd2)
        pz3 = M.FatfishPromise(TzCtx("Asia/Tokyo"), {"basic": {"tz": "Asia/Shanghai"}})
        check(pz3._tz_from == "plugin" and pz3.tz_label == "北京时间" and pz3.store.data["stats"].get(M.TZ_LEGACY_KEY) is False,
              "老用户存着以前的默认 Asia/Shanghai：照旧（不算清空过）")
        dd3 = TMP / "new_install"
        dd3.mkdir(parents=True, exist_ok=True)
        with_dir(dd3)
        pz4 = M.FatfishPromise(TzCtx("Asia/Tokyo"), {})
        check(pz4._tz_from == "astrbot" and not pz4.store.data["stats"].get(M.TZ_LEGACY_KEY), "新装（没有存档）：留空就是跟 AstrBot")
        res = await pz.doctor(force=True)
        tzi = next(x for x in res["items"] if x["id"] == "tz")
        check(tzi["ref"] == "plugin:basic.tz" and "local" in tzi["fix"] and "跟服务器" in tzi["title"], "体检那一项写着怎么改（填 AstrBot 的时区 / 填 local）", tzi)
    finally:
        M.StarTools = real


async def noted_hold():
    print("\n[26 统一做法十一.4「这一阵」：面板设了这里先别认答应的事 → 真的不记、也不花钱去认；它说要去睡照样算；别的群照常；"
          "「/说到做到」第一行下面写着；撤销以后照常；新的插件实例读同一个存档还在、到点的没了]")
    real = M.StarTools
    dd = TMP / "noted_hold"
    dd.mkdir(parents=True, exist_ok=True)
    M.StarTools = types.SimpleNamespace(get_data_dir=lambda name: dd)
    try:
        p, ctx, box = plugin({}, DAY)
        p.seen.saw(G1, "高三一班")
        ref = p.seen.view()[0]["ref"]
        check(ref == p.masker.key("c", G1) and p.seen.from_ref(ref) == G1 and "7001" not in json.dumps(p.seen.view(), ensure_ascii=False),
              "见过的群：面板只拿 ref 和打码的编号（ref 认得回这个群，原号只在存档里）", p.seen.view())
        r = p.panel_holds.add("noted", ref, hours=2, show=p.masker.where(G1), now=DAY)
        check(r["ok"] and r["id"] == f"noted|{ref}" and "7001" not in json.dumps(p.store.data[M.HOLD_SECTION], ensure_ascii=False),
              "设上了：存档里只有群的编号（masker.key），没有原号", p.store.data.get(M.HOLD_SECTION))
        ctx.reply = items(WAKE)
        await sent(p, Ev(AMU, ASK, reply=SAY))
        sk = [x for x in events(p, "skip") if x.get("cat") == "noted"]
        check(not p.table.pending() and not ctx.prompts and sk and "面板设了先别认答应的事" in sk[0]["text"] and "阿木" not in sk[0]["text"],
              "这个群：它说「好 明早8点叫你起床」→ 不记、也没叫模型去认（不花钱）；「没记上的」记一条原因（打码）", (p.table.pending(), ctx.prompts, sk[:1]))
        ctx.reply = items({"type": "hold", "kind": "sleep", "minutes": None, "quote": "我去睡了"})
        await sent(p, Ev(AMU, "晚安", reply="困了 我去睡了"))
        check(p.holds.live(G1, DAY + 5), "它说「我去睡了」照样算（先别认的只是答应的事；说了去睡只会让它更安静）")
        p.holds.release(conv=G1, by="面板", now=DAY + 6)
        G2_ = "napcat:GroupMessage:7002"
        ctx.reply = items(WAKE)
        await sent(p, Ev(AMU, ASK, reply=SAY, gid="7002"))
        check(len(p.table.pending()) == 1 and p.table.pending()[0]["conv"] == G2_, "别的群（没设）：照常记", p.table.pending())
        txt = p.cmd_text(Ev(AMU, "/说到做到"), "", "")
        check(txt.startswith("临时：面板设了先别认答应的事（到 ") and "这段时间它答应的不记（到点自己恢复）" in txt.splitlines()[0],
              "（十一.6）「/说到做到」看自己的那一页：第一行写着这里的临时设置（到几点）", txt[:200])
        r2 = p.panel_holds.add("noted", "*", hours=1, show="所有群", now=DAY)
        check(p._noted(G2_, "group", DAY) and p._noted("napcat:FriendMessage:10001", "private", DAY) is None,
              "「所有群」那条：别的群也算；私聊不算（私聊要单独设「私聊」）")
        p.save(force=True)
        p2 = M.FatfishPromise(Ctx(), {})
        check(p2._noted(G1, "group", DAY + 60) and p2._noted(G2_, "group", DAY + 60) and len(p2.panel_holds.view(DAY + 60)["rows"]) == 2
              and p2.seen.from_ref(ref) == G1,
              "（十一.8）新建一个插件实例读同一个数据目录（重启 / 重载）：「这一阵」那两条还在、选群下拉的群也在", p2.panel_holds.view(DAY + 60))
        check(p2._noted(G2_, "group", DAY + 3601) is None and p2._noted(G1, "group", DAY + 3601),
              "到点懒失效：1 小时的「所有群」那条过了就没了，2 小时的这个群的还在（存的是绝对时间，重启照算）")
        u = p.panel_holds.undo(r["id"], now=DAY + 60)
        p.panel_holds.undo(r2["id"], now=DAY + 60)
        check(u["ok"] and u["msg"].startswith("撤销了：") and p._noted(G1, "group", DAY + 61) is None, "撤销：马上恢复", u)
        ctx.prompts.clear()
        ctx.reply = items(WAKE)
        await sent(p, Ev(AMU, ASK, reply=SAY))
        check(len([t for t in p.table.pending() if t["conv"] == G1]) == 1 and ctx.prompts, "撤销以后：它再答应，照常认、照常记", p.table.pending())
        M.StarTools = real  # 下面这个是另一个插件（新的数据目录）
        p3, ctx3, box3 = plugin({}, DAY)
        p3.panel_holds.add("noted", "p", hours=2, show="私聊", now=DAY)
        ctx3.reply = items(WAKE)
        await sent(p3, Ev(AMU, ASK, reply=SAY, gid=""))
        check(not p3.table.pending() and not ctx3.prompts and p3._noted(G1, "group", DAY) is None,
              "「私聊」那条：私聊里答应的不记；群里不受影响", p3.table.pending())
    finally:
        M.StarTools = real


def fk_extra(e, k):
    return e.get_extra(k)


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)  # 假的插件数据目录：用完就删
ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
