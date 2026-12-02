#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
端到端测试（11-27 e2e 第 1 轮）：真 AstrBot（4.29.4 / 4.30.0b2）+ 这个插件 + 假 QQ + 假模型 —— 跟 AstrBot 自己的东西打交道的那几样
  B（promise-02；v0.3.0 Mario 定的）模型先调一次 future_task（create、run_at = 明早 8 点）再说「好 明天早上 8 点提醒你交表」→ 这一轮
    整个交给 AstrBot：表里没有新的一件、假模型一次都没被叫去认、「最近发生的」里写着「这一轮交给 AstrBot」；面板 state 里
    AstrBot「未来任务」页的件数（context.cron_manager.list_jobs）多了这一件；future_task 回 error（没给 note）→ 照认、照记
  C（promise-C1）回复超过 forward_threshold → 包成合并转发发出去（假 QQ 认 send_group_forward_msg）→ 照样记进表；
    模型带思考（reasoning_content 里写「我先去睡了」）、开了显示思考 → 群里看得到那段思考，但不记约束、不调抽取
  D（报错识别，两版各一条）聊天时假模型返回 500（报错原文里带着「提醒你交作业」「我去睡了」）→ AstrBot 把报错当回复发出去
    （4.30 还会触发发完那一步）→ 不调抽取、什么都不记
  E（promise-01）机器人在群里说了「我去睡了」；AstrBot 定时任务（面板接口建的、马上跑）唤醒同一个会话 → 照常执行（send_message_to_user
    发进群）、约束不结束、它在定时任务里说的「我再提醒你们」不当成答应了谁；真人再 @ 才算叫醒（状态里写的是那个人）
  F（统一做法一.5 追加输入）「不理某人」期间 A 的 @ 正在回（假模型故意慢 3 秒），被挡的人这时 @ 它 → 这句没被并进那一轮；
    「少说两句」期间（开了自带主动回复的群）没 @ 的那句也没被并进去（4.30 靠入口闸门 + agent_stop_requested；4.29.4 同场景结果一样）
  G（promise-22 / 03）会话里关了本插件（4.30 会话覆盖 disabled_plugins / 4.29.4 会话管理）→ 不注入、不抽取、到点不发、记没做成写原因；
    给会话设人格（4.30 会话覆盖 / 4.29.4 会话管理的 persona_id）→ 到点那句的系统提示是这个人格；设成不要人格 → 没有人格提示；
    没设的照旧是 AstrBot 的默认人格
  H 体检：能力几行写对了这一版走哪一路（追加输入、报错识别、会话开关、模型）；私聊「/说到做到 体检」能跑、只读（不叫模型）
  T（promise-C1，11-27 e2e 第 2 轮）重启时打开 AstrBot 自带的语音回复（TTS 提供商是「OpenAI TTS(API)」，接假模型那台的
    /v1/audio/speech）和文转图（本地画图，不连外网）；一个群在会话里关掉语音（4.30 会话覆盖 / 4.29.4 会话管理）走文转图 →
    发出去的是语音（record 段）/ 图片（image 段），一个字都没有 → 照样认出它答应了什么、记进表；体检写着语音回复、文转图开着；
    到点两件都照常发、@ 他
  S（流式降级）重启时打开流式输出 → 承诺照样记上（模型回完那一步兜底）、体检报「流式输出开着」、日志一个对话只说一次
  最后几条固定（统一做法五.2）：开机日志只有体检的问题行 + 汇总；日志里没有 Traceback；隐私守护 —— 不带 full 的 state / doctor / spend、
    指令回复、本插件自己的日志行里，搜不到测试用的号码、名字、群名
用法：python tests/e2e_host.py [插件目录 默认上一层] [--keep] [--alone]
  没有兄弟插件逻辑（--alone 照认、不影响）；要装了 astrbot（测过 4.29.4、4.30.0b2）的 Python，另外要 aiohttp、pyjwt、websockets
  只在临时文件夹里跑：模型、QQ 都是假的，不连外网；端口用空闲的，几个测试同时跑互不打架
"""

import asyncio
import importlib.metadata
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakehost as fh  # noqa: E402

SRC = fh.plugin_src()
PNAME = SRC.name
KEEP = "--keep" in sys.argv
try:
    VER = importlib.metadata.version("AstrBot")
except Exception:  # noqa: BLE001
    VER = ""
V430 = VER.startswith("4.30")
SELF, ADMIN, AMU, XC, LW, AZ = 99999, 10001, 20002, 30003, 40004, 50005  # 号都是编的
GF, GE, GC, GS1, GS2, GD, GP, GT = 7101, 7102, 7103, 7104, 7105, 7106, 7107, 7108
GV, GI = 7109, 7110  # T：语音回复的群、文转图的群
NAMES = {SELF: "大肥鱼", ADMIN: "管理员", AMU: "阿木", XC: "小橙", LW: "老王", AZ: "阿珍"}
GROUPS = {GF: "七班家长群", GE: "周末羽毛球", GC: "楼下奶茶店", GS1: "猫咪互助会", GS2: "考研打卡营", GD: "租房信息站",
          GP: "读书分享会", GT: "篮球约球群", GV: "广场舞小分队", GI: "周末烘焙课"}
LEAKS = fh.Leaks([SELF, ADMIN, AMU, XC, LW, AZ, *GROUPS], [n for k, n in NAMES.items() if k not in (SELF, ADMIN)] + list(GROUPS.values()))
FORWARD = 60  # 这台 AstrBot 的 forward_threshold：超过 60 个字的回复包成合并转发
LONG = ("好的没问题，这事我记住了：明天下午 3 点提醒你开会，到时候我会准时在群里叫你，别担心会忘记哦。"
        "会议材料记得提前准备好，投影仪的线也别忘了带上，有什么要我帮忙查的随时说一声就行")  # 80 多个字：超过 FORWARD
T2I = 50  # T：文转图的字数门槛（AstrBot 最低 50）—— 只在 T 那次开机打开文转图
LONG_T2I = ("好的没问题，10 分钟后提醒你晒被子，到时候我会准时在群里叫你。今天太阳这么好，被子晒一晒盖着会很舒服，"
            "中途记得翻个面，收回来之前再拍一拍灰哦")  # 70 多个字：超过 T2I
CRON_TEXT = "（定时任务）该喝水了，明天早上 8 点我再提醒你们"
PERSONA = "e2e_cat"
PERSONA_PROMPT = "你是一只叫小鱼干的猫（e2e 测试用的人格）"
R = fh.Results()
check = R.check
RUN_AT = {}  # future_task 的 run_at（ISO，北京时间）：开头按真的钟算好（插件的钟这时还没拨过）


# ───────────── 假模型怎么回 ─────────────
def bot_said(prompt):
    m = re.search(r"机器人回：「(.*?)」\n对方挂着的事", prompt, re.S)
    return m.group(1) if m else ""


def extract_items(bot):
    """假的抽取模型：照机器人回的那句给 items"""
    def task(what, when, quote):
        return {"type": "task", "what": what, "when": when, "repeat": "", "via": "", "quote": quote}

    for key, what, when in (("明天早上 8 点提醒你交表", "提醒他交表", "明天早上8点"), ("明天早上 9 点提醒你交钱", "提醒他交钱", "明天早上9点"),
                            ("明天下午 3 点提醒你开会", "提醒他开会", "明天下午3点"), ("后天早上 8 点提醒你交报告", "提醒他交报告", "后天早上8点"),
                            ("明天早上 8 点提醒你交作业", "提醒他交作业", "明天早上8点"), ("明天早上 8 点我再提醒你们", "提醒大家喝水", "明天早上8点"),
                            ("10 分钟后提醒你晒被子", "提醒他晒被子", "10分钟后")):
        if key in bot:
            return [task(what, when, key)]
    m = re.search(r"10 分钟后提醒你(\S+)", bot)
    if m:
        return [task(f"提醒他{m.group(1)}", "10分钟后", f"10 分钟后提醒你{m.group(1)}")]
    if "不理你了" in bot:
        return [{"type": "hold", "kind": "ignore", "minutes": None, "quote": "不理你了"}]
    if "少说两句" in bot:
        return [{"type": "hold", "kind": "quiet", "minutes": None, "quote": "少说两句"}]
    for q in ("我先去睡了", "我去睡了"):
        if q in bot:
            return [{"type": "hold", "kind": "sleep", "minutes": None, "quote": q}]
    return []


def chat(req):
    u = req["user_all"]
    if "明早8点提醒我交表" in u:
        if req["after_tool"]:
            return "好 明天早上 8 点提醒你交表"
        return {"tool": "future_task", "args": {"action": "create", "name": "交表", "note": "提醒他交表", "run_once": True, "run_at": RUN_AT["8"]}}
    if "明早9点提醒我交钱" in u:
        if req["after_tool"]:
            return "好 明天早上 9 点提醒你交钱"
        return {"tool": "future_task", "args": {"action": "create", "name": "交钱", "run_once": True, "run_at": RUN_AT["9"]}}  # 没给 note → error
    if "画成图" in u:
        return LONG_T2I
    if "说长一点" in u:
        return LONG
    if "你困不困" in u:
        return {"text": "还好 不困", "reasoning": "嗯……今天有点累，我先去睡了"}
    if "这句会报错" in u:
        return {"status": 500, "body": "明天早上 8 点提醒你交作业，我去睡了"}
    if "讲个慢故事" in u:
        return {"text": "从前有座山，山上有座庙（故事讲完了）", "delay": 3}
    m = re.search(r"10分钟后提醒我(\S+)", u)
    if m:
        return f"行 10 分钟后提醒你{m.group(1)}"
    for key, out in (("晚安", "我去睡了 晚安"), ("你好烦", "哼 不理你了"), ("你话太多了", "好 我少说两句"),
                     ("后天早上8点提醒我交报告", "好 后天早上 8 点提醒你交报告")):
        if key in u:
            return out
    return f"收到第{len(model.calls['chat'])}句"


def speak(req):
    for key, out in (("取钥匙", "该取钥匙啦"), ("浇水", "该浇水啦"), ("喂鱼", "该喂鱼啦"), ("洗碗", "该洗碗啦"),
                     ("收被子", "该收被子啦"), ("晒被子", "该晒被子啦")):
        if key in req["last"]:
            return out
    return "到点啦"


def route(req):
    k = req["kind"]
    if k == "extract":
        return {"text": json_items(extract_items(bot_said(req["last"])))}
    if k == "cron":
        if req["after_tool"]:
            return "Task complete"
        return {"tool": "send_message_to_user", "args": {"messages": [{"type": "plain", "text": CRON_TEXT}]}}
    if k == "speak":
        return speak(req)
    if k == "judge":
        return '{"bot": false, "mixed": false, "confidence": 85, "why": "真人"}'
    return chat(req)


def json_items(items):
    return json.dumps({"items": items}, ensure_ascii=False)


model = fh.FakeModel(route)


# ───────────── 看状态的小工具 ─────────────
def task_of(st, what, who=AMU):
    return next((t for t in (st.get("pending") or []) + (st.get("paused") or []) + (st.get("past") or [])
                 if t.get("what") == what and (who is None or t.get("who") == str(who))), None)


def holds_in(st, gid, key="live"):
    return [h for h in (st.get("holds") or {}).get(key) or [] if str(h.get("conv", "")).endswith(f":{gid}")]


def live_hold(st, gid):
    hs = holds_in(st, gid)
    return hs[0] if hs else None


def ev_texts(st):
    return [str(e.get("text") or "") for e in st.get("events") or []]


async def wait_for(fn, timeout=10.0):
    end = time.monotonic() + timeout * fh.SLOW
    while time.monotonic() < end:
        try:
            if fn():
                return True
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.2)
    return False


def setup_cfg(cfg):
    # F：GS2 开 AstrBot 自带的主动回复（概率 1 = 每句没 @ 的都接）—— 看「少说两句」期间没 @ 的那句是不是真的挡住、没被并进别人那一轮
    cfg["provider_ltm_settings"]["active_reply"] = {"enable": True, "method": "possibility_reply", "possibility_reply": 1.0, "whitelist": [str(GS2)]}
    cfg["platform_settings"]["forward_threshold"] = FORWARD  # C：长回复转合并转发
    cfg["provider_settings"]["display_reasoning_text"] = True  # C：显示思考


async def main():
    now = time.time()
    # 插件的规矩（core/when.py）：北京时间凌晨 5 点以前说的「明早」= 睡醒以后那个白天 = 日历上的今天。按日历「明天」算的话，
    # 北京 0～5 点（UTC 16～21 点，每周一 03:17 的定时那次也在里面）跑时 run_at 跟插件认的差一天、对不上
    md = 0 if time.gmtime(now + fh.BJ).tm_hour < 5 else 1
    RUN_AT["8"] = time.strftime("%Y-%m-%dT08:00:00+08:00", time.gmtime(fh.bj_epoch(md, 8, base=now) + fh.BJ))
    RUN_AT["9"] = time.strftime("%Y-%m-%dT09:00:00+08:00", time.gmtime(fh.bj_epoch(md, 9, base=now) + fh.BJ))
    RUN_AT["late"] = time.strftime("%Y-%m-%dT23:00:00+08:00", time.gmtime(fh.bj_epoch(1, 23, base=now) + fh.BJ))
    await model.start()
    host = fh.Host(SRC, model, "promise-host", SELF, admins=[ADMIN],
                   test_env={"FATFISH_PROMISE_TEST": "1", "FATFISH_PROMISE_TEST_TICK": "1"})
    host.setup(setup_cfg)
    host.start()
    replies = []  # 指令的回话（隐私守护最后一起搜）
    qq = fh.FakeQQ(SELF, host.ws_port, NAMES, GROUPS)
    try:
        await qq.connect()
        up = await host.wait_log("已启用", 1, 40)
        await asyncio.sleep(2)
        text = host.log_text()
        check(up and re.search(r"\[说到做到\] v\d+\.\d+\.\d+ 已启用", text) and "测试模式" in text and not fh.real_tracebacks(text),
              f"A AstrBot {VER or '?'} 起来了、插件加载了（测试模式能拨钟）、没有报错", text[-1500:])

        # ═════════ B future_task 让路（promise-02）═════════
        print("\n[B（promise-02 / v0.3.0）模型这一轮用 AstrBot 自带的定时任务 future_task 定了 → 这一轮交给 AstrBot：不记、不调模型认；future_task 回 error → 照记]")
        n_ex = len(model.calls["extract"])
        got = await qq.ask(GF, AMU, "明早8点提醒我交表", timeout=25)
        check(got and "明天早上 8 点提醒你交表" in got[-1]["text"], "机器人先调 future_task（create、run_at = 明早 8 点），再回「好 明天早上 8 点提醒你交表」", got)
        tr = [c for c in model.calls["chat"] if c["after_tool"] and "明早8点提醒我交表" in c["user_all"]]
        check(bool(tr) and "Scheduled future task" in tr[-1]["last"] and "future_task" in tr[0]["tools"],
              "AstrBot 真把定时任务建上了（工具回的是 Scheduled future task）", tr[-1]["last"][:200] if tr else [c["user_all"][:40] for c in model.calls["chat"][-3:]])
        st = await host.until(lambda s: any("这一轮交给 AstrBot" in x for x in ev_texts(s)), 20)
        check(any("这一轮交给 AstrBot" in x and "定时任务" in x for x in ev_texts(st)), "「最近发生的」里写着「这一轮交给 AstrBot」（模型用了它自带的定时任务）",
              ev_texts(st)[:5])
        check(not task_of(st, "提醒他交表"), "表里没有新的一件（不会到点两边各提醒一次）", task_of(st, "提醒他交表"))
        await asyncio.sleep(2)
        check(len(model.calls["extract"]) == n_ex, "（Mario 定的）这一轮一次都没叫模型去认它答应了什么（不花钱）", len(model.calls["extract"]) - n_ex)
        rec = [x for x in (st.get("rejects") or {}).get("recent") or [] if x.get("kind") == "yield"]
        check(rec and rec[0].get("cat") == "future_task" and "AstrBot" in str(rec[0].get("label")), "面板「最近没记上的」里归成「交给了 AstrBot 的定时任务」一类",
              rec[:1])
        st = await host.until(lambda s: ((s.get("astrbot_cron") or {}).get("n") or 0) >= 1, 45)
        check(((st.get("astrbot_cron") or {}).get("n") or 0) >= 1,
              "（十.7）面板 state 带 AstrBot「未来任务」页的件数（走 context.cron_manager.list_jobs）：模型刚建的那一件算进去了", st.get("astrbot_cron"))
        got = await qq.ask(GF, AMU, "明早9点提醒我交钱", timeout=25)
        check(got and "明天早上 9 点提醒你交钱" in got[-1]["text"], "（对照）模型调 future_task 没给 note，再回「好 明天早上 9 点提醒你交钱」", got)
        tr = [c for c in model.calls["chat"] if c["after_tool"] and "明早9点提醒我交钱" in c["user_all"]]
        check(tr and tr[-1]["last"].lstrip().lower().startswith("error:"), "future_task 回的是 error（任务没建成）", tr[-1]["last"][:120] if tr else None)
        st = await host.until(lambda s: task_of(s, "提醒他交钱"), 20)
        t = task_of(st, "提醒他交钱")
        check(t and t["status"] == "pending" and "09:00" in t.get("when", ""), "定时任务没建成 → 不交出去，照认、照记进表（明早 09:00）", t)

        # ═════════ C 合并转发 / 显示思考（promise-C1）═════════
        print("\n[C（promise-C1）长回复包成合并转发：照样记；开了显示思考：思考里的「我先去睡了」不算它说的]")
        got = await qq.ask(GF, AMU, "说长一点：明天下午3点提醒我开会", timeout=15)
        check(got and got[-1]["forward"] and "明天下午 3 点提醒你开会" in got[-1]["text"],
              f"超过 {FORWARD} 个字：AstrBot 把这句包成合并转发发出去（send_group_forward_msg）", got)
        st = await host.until(lambda s: task_of(s, "提醒他开会"), 20)
        t = task_of(st, "提醒他开会")
        check(t and t["status"] == "pending" and "15:00" in t.get("when", ""), "合并转发里的那句照样认出来、记进表（明天 15:00）", t)
        n_ex = len(model.calls["extract"])
        await asyncio.sleep(1.5)
        got = await qq.ask(GF, AMU, "你困不困", timeout=15)
        allt = "".join(s["text"] for s in got)
        check(got and "我先去睡了" in allt and "还好 不困" in allt, "开了显示思考：发出去的字里带着那段思考（里面写着「我先去睡了」）", got)
        await asyncio.sleep(3)
        st = await host.state()
        check(not live_hold(st, GF), "思考里的「我先去睡了」不算它说的：这个群没记约束", holds_in(st, GF))
        check(len(model.calls["extract"]) == n_ex, "也没为那段思考去调抽取（不花钱）", len(model.calls["extract"]) - n_ex)

        # ═════════ D 报错识别（两版各一条）═════════
        print("\n[D 报错识别：聊天时模型返回 500 → AstrBot 把报错当回复发出去 → 不调抽取、什么都不记]")
        n_ex, n_rej, t0 = len(model.calls["extract"]), len((st.get("rejects") or {}).get("recent") or []), qq.mark()
        await qq.say(GE, AMU, "这句会报错", at_bot=True)
        got = await qq.wait(lambda s: s["gid"] == GE, t0, timeout=70)
        errs = [c for c in model.calls["chat"] if "这句会报错" in c["user_all"]]
        check(errs and all(c.get("status") == 500 for c in errs), f"假模型回了 500（AstrBot 一共请求了 {len(errs)} 次）")
        etext = "".join(s["text"] for s in got)
        check(got and ("500" in etext or "错误" in etext or "Error" in etext) and "提醒你交作业" in etext,
              "AstrBot 把报错当回复发进了群（报错原文里带着「提醒你交作业」「我去睡了」）", etext[:300])
        await asyncio.sleep(3)
        st = await host.state()
        check(len(model.calls["extract"]) == n_ex, "报错文案不当成它说的话：不调抽取（不花钱）", len(model.calls["extract"]) - n_ex)
        check(not task_of(st, "提醒他交作业") and not live_hold(st, GE), "什么都不记：表里没有「提醒他交作业」、这个群也没有约束",
              (task_of(st, "提醒他交作业"), holds_in(st, GE)))
        check(len((st.get("rejects") or {}).get("recent") or []) == n_rej, "也没记一条「没记上」（根本没去认）")

        # ═════════ E AstrBot 定时任务唤醒（promise-01）═════════
        print("\n[E（promise-01）它说了「我去睡了」→ AstrBot 定时任务唤醒同一个会话：照常执行、约束不结束、不算叫醒]")
        got = await qq.ask(GC, XC, "晚安")
        check(got and "我去睡了" in got[-1]["text"], "（准备）机器人在这个群说「我去睡了 晚安」", got)
        st = await host.until(lambda s: live_hold(s, GC), 12)
        h0 = live_hold(st, GC)
        check(h0 and h0["kind"] == "sleep", "（准备）约束记上了：这个群里在睡觉", h0)
        await asyncio.sleep(2)
        n_ex, n_cron, t0 = len(model.calls["extract"]), len(model.calls["cron"]), qq.mark()
        code, d = await host.cron_create(f"napcat:GroupMessage:{GC}", "到点提醒大家喝水（e2e 的定时任务）", RUN_AT["late"])
        job = (d or {}).get("data") if isinstance(d, dict) else None
        job = job if isinstance(job, dict) else {}
        check(code == 200 and job.get("job_id"), "（准备）用 AstrBot 的定时任务接口建了一个（发到这个群，明晚才到点）", d)
        code2, d2 = await host.cron_run(job.get("job_id") or "x")
        got = await qq.wait(lambda s: s["gid"] == GC and "该喝水了" in s["text"], t0, timeout=40)
        check(got, "马上跑一次：定时任务照常执行（模型用 send_message_to_user 把那句发进群）—— 它说过去睡了也不挡", (code2, d2, got))
        cr = model.calls["cron"][n_cron:]
        check(cr and not any("你刚回来" in c["everything"] or "叫回来的" in c["everything"] for c in cr),
              "定时任务那一轮给模型的状态里没有「你刚回来…是谁叫回来的」（不算叫醒）", [c["everything"][-300:] for c in cr[:1]])
        await asyncio.sleep(3)
        st = await host.state()
        h1 = live_hold(st, GC)
        check(h1 and h1.get("id") == h0.get("id"), "约束不结束（还是原来那条）", (h0, h1))
        check(not [b for b in holds_in(st, GC, "hist") if b.get("how") == "woke"] and not holds_in(st, GC, "awake"), "也没记成被叫醒 / 临时醒着")
        check(len(model.calls["extract"]) == n_ex and not task_of(st, "提醒大家喝水", None),
              "它在定时任务里说的「明天早上 8 点我再提醒你们」不当成答应了谁（不抽取、不进表）", len(model.calls["extract"]) - n_ex)
        await asyncio.sleep(1.5)
        got = await qq.ask(GC, AZ, "醒醒 有事找你")
        back = model.calls["chat"][-1]["last"] if model.calls["chat"] else ""
        check(got and "是「阿珍」叫回来的" in back, "真人 @ 它才算叫醒：状态里写的是这个人（不是定时任务）", back[-400:])

        # ═════════ F 追加输入（统一做法一.5）═════════
        print("\n[F 追加输入：被挡的人在别人那一轮还在回的时候 @ 它 / 说话 → 不并进那一轮（4.30 入口闸门；4.29.4 同场景）]")
        got = await qq.ask(GS1, LW, "你好烦")
        check(got and "不理你了" in got[-1]["text"], "（准备）机器人对老王说「哼 不理你了」", got)
        st = await host.until(lambda s: any(h["kind"] == "ignore" for h in holds_in(s, GS1)), 12)
        check(any(h["kind"] == "ignore" for h in holds_in(st, GS1)), "（准备）约束记上了：这个群里不理老王", holds_in(st, GS1))
        await asyncio.sleep(1.5)
        t0, nc = qq.mark(), len(model.calls["chat"])
        await qq.say(GS1, AMU, "讲个慢故事", at_bot=True)
        ok = await wait_for(lambda: any("讲个慢故事" in c["user_all"] for c in model.calls["chat"][nc:]), 12)
        await qq.say(GS1, LW, "理我一下嘛", at_bot=True)
        await qq.wait(lambda s: s["gid"] == GS1, t0, timeout=20)
        await asyncio.sleep(4 * fh.SLOW)
        sent, calls = qq.since(t0, GS1), model.calls["chat"][nc:]
        check(ok and len(sent) == 1 and "故事讲完了" in sent[0]["text"], "阿木那一轮照常回完（群里只回了这一条）", sent)
        check(not any("理我一下嘛" in c["everything"] for c in calls), "老王（被「不理」）这时 @ 它：这句没被并进阿木那一轮（发给模型的请求里没有）",
              [c["user_all"][:40] for c in calls])
        check(sum(1 for c in calls if "讲个慢故事" in c["user_all"]) == 1, "那一轮没被打断重说（模型只被叫了一次）", len(calls))
        check("理我一下嘛" in host.log_text(), "（对照）老王那句 AstrBot 真收到了")
        got = await qq.ask(GS2, AMU, "大家好")
        check(bool(got), "（准备）有人 @ 机器人：回了（这个群有了对话，自带的主动回复才接得上）", got)
        await asyncio.sleep(1.5)
        got = await qq.ask(GS2, LW, "今天吃什么", at_bot=False)
        check(bool(got), "（对照）这个群开了自带的主动回复：没 @ 的话平时会接", got)
        await asyncio.sleep(1.5)
        got = await qq.ask(GS2, AMU, "你话太多了")
        check(got and "少说两句" in got[-1]["text"], "（准备）机器人说「好 我少说两句」", got)
        st = await host.until(lambda s: any(h["kind"] == "quiet" for h in holds_in(s, GS2)), 12)
        check(any(h["kind"] == "quiet" for h in holds_in(st, GS2)), "（准备）约束记上了：这个群里少说两句（没 @ 的不接）", holds_in(st, GS2))
        await asyncio.sleep(1.5)
        t0, nc = qq.mark(), len(model.calls["chat"])
        await qq.say(GS2, AMU, "讲个慢故事", at_bot=True)
        ok = await wait_for(lambda: any("讲个慢故事" in c["user_all"] for c in model.calls["chat"][nc:]), 12)
        await qq.say(GS2, LW, "今天天气真好", at_bot=False)
        await qq.wait(lambda s: s["gid"] == GS2, t0, timeout=20)
        await asyncio.sleep(4 * fh.SLOW)
        sent, calls = qq.since(t0, GS2), model.calls["chat"][nc:]
        check(ok and len(sent) == 1 and "故事讲完了" in sent[0]["text"], "少说两句期间：阿木 @ 的那一轮照常回完（只回了这一条）", sent)
        check(not any("今天天气真好" in c["everything"] for c in calls), "老王没 @ 的那句（自带的主动回复本来会接）没被并进那一轮，也没另开一轮",
              [c["user_all"][:40] for c in calls])

        # ═════════ G 会话开关（promise-22）/ 人格（promise-03）═════════
        print("\n[G（promise-22 / 03）会话里关了本插件 → 不注入、不抽取、到点不发；会话设了人格 → 到点那句用它；不要人格 → 没有人格提示]")
        ud, up = f"napcat:GroupMessage:{GD}", f"napcat:GroupMessage:{GP}"
        await qq.ask(GD, AMU, "10分钟后提醒我取钥匙")
        st = await host.until(lambda s: task_of(s, "提醒他取钥匙"), 15)
        check((task_of(st, "提醒他取钥匙") or {}).get("status") == "pending", "（准备）要关插件的群里先记上一件「10 分钟后提醒他取钥匙」")
        await qq.ask(GP, AMU, "10分钟后提醒我浇水")
        await asyncio.sleep(1.2)
        await qq.ask(GF, AMU, "10分钟后提醒我洗碗")
        st = await host.until(lambda s: task_of(s, "提醒他浇水") and task_of(s, "提醒他洗碗"), 15)
        check(task_of(st, "提醒他浇水") and task_of(st, "提醒他洗碗"), "（准备）另两个群各记上一件（一个要设人格、一个不动）")
        code, d = await host.create_persona(PERSONA, PERSONA_PROMPT)
        check(code == 200 and (d or {}).get("status") == "ok", f"（准备）在 AstrBot 里建了一个人格 {PERSONA}", d)
        if V430:
            c1 = await host.session_rule(ud, "config_overrides", {"disabled_plugins": [PNAME]})
            c2 = await host.session_rule(up, "config_overrides", {"agent.config.persona.persona_id": PERSONA})
        else:
            c1 = await host.session_rule(ud, "session_plugin_config", {"enabled_plugins": [], "disabled_plugins": [PNAME]})
            c2 = await host.session_rule(up, "session_service_config", {"persona_id": PERSONA})
        check(all(c[0] == 200 and (c[1] or {}).get("status") == "ok" for c in (c1, c2)),
              "（准备）" + ("4.30 会话覆盖" if V430 else "4.29.4 会话管理") + "：一个群关了本插件、一个群用人格 " + PERSONA, (c1, c2))
        await asyncio.sleep(11)  # fishkit.hook_allows 按会话缓存 10 秒（4.29.4 那一路）
        nc = len(model.calls["chat"])
        got = await qq.ask(GD, AMU, "在吗")
        last = model.calls["chat"][-1]["last"] if len(model.calls["chat"]) > nc else ""
        check(got and last and "# 说到做到" not in last, "关了本插件的群：这一轮不注入（他挂着的那件也不提）", last[-300:])
        n_ex = len(model.calls["extract"])
        await asyncio.sleep(1.2)
        got = await qq.ask(GD, AMU, "10分钟后提醒我拿快递")
        await asyncio.sleep(3)
        st = await host.state()
        check(got and "拿快递" in got[-1]["text"] and len(model.calls["extract"]) == n_ex and not task_of(st, "提醒他拿快递"),
              "关了本插件的群：它答应的不去抽取、不进表", (got, len(model.calls["extract"]) - n_ex))
        n_sp, t0 = len(model.calls["speak"]), qq.mark()
        await host.action(op="test_clock", offset=float(st.get("offset") or 0) + 11 * 60)
        st = await host.until(lambda s: all((task_of(s, w) or {}).get("status") in ("done", "missed") for w in ("提醒他浇水", "提醒他洗碗", "提醒他取钥匙")), 40)
        td = task_of(st, "提醒他取钥匙")
        why = f"{(td or {}).get('why') or ''} {(td or {}).get('apo_why') or ''}"
        check(td and td["status"] == "missed" and "插件被关了" in why, "关了本插件的群：到点不发，记成没做成、写明原因（这个会话里插件被关了）", td)
        check(not qq.since(t0, GD), "那个群里一条都没发", qq.since(t0, GD))
        sp = model.calls["speak"][n_sp:]
        spp = [c for c in sp if "浇水" in c["last"]]
        spd = [c for c in sp if "洗碗" in c["last"]]
        check((task_of(st, "提醒他浇水") or {}).get("status") == "done" and spp and PERSONA_PROMPT in spp[-1]["sys"],
              f"设了人格的群：到点那句的系统提示用的是这个会话的人格 {PERSONA}", spp[-1]["sys"][:200] if spp else sp)
        check(spd and PERSONA_PROMPT not in spd[-1]["sys"] and "helpful" in spd[-1]["sys"], "没设的群：照旧是 AstrBot 的默认人格",
              spd[-1]["sys"][:200] if spd else sp)
        check(not any(c for c in sp if "取钥匙" in c["last"]), "关了本插件的那件：没叫模型写")
        st = await host.until(lambda s: (s.get("speak_last") or {}).get("persona"), 5)
        check((st.get("speak_last") or {}).get("persona") in (PERSONA, "default"), "面板 speak_last 记着到点那句用的人格（没有原话、没有号码）",
              st.get("speak_last"))
        if V430:
            c3 = await host.session_rule(up, "config_overrides", {"agent.config.persona.persona_id": "[%None]"})
        else:
            c3 = await host.session_rule(up, "session_service_config", {"persona_id": "[%None]"})
        check(c3[0] == 200 and (c3[1] or {}).get("status") == "ok", "（准备）那个群改成「不要人格」", c3)
        await asyncio.sleep(1.5)
        await qq.ask(GP, AMU, "10分钟后提醒我喂鱼")
        st = await host.until(lambda s: (task_of(s, "提醒他喂鱼") or {}).get("status") == "pending", 15)
        n_sp = len(model.calls["speak"])
        await host.action(op="test_clock", offset=float(st.get("offset") or 0) + 11 * 60)
        st = await host.until(lambda s: (task_of(s, "提醒他喂鱼") or {}).get("status") == "done", 40)
        spn = [c for c in model.calls["speak"][n_sp:] if "喂鱼" in c["last"]]
        check(spn and not spn[-1]["sys"].strip(), "设成不要人格：到点那句没有人格提示（系统提示是空的）", spn[-1]["sys"][:200] if spn else None)

        # ═════════ H 体检（能力几行、只读）═════════
        print("\n[H 体检：能力几行写对了这一版走哪一路；「/说到做到 体检」能跑、只读]")
        dj = await host.doctor(refresh=True)
        dd0 = dj.get("data") or {}
        items = {x.get("id"): x for x in (dd0.get("items") or [])}
        a = items.get("caps.steering") or {}
        check(a.get("now") == ("any_sender" if V430 else "same_sender") and ("4.30" if V430 else "4.29.4") in str(a.get("title")),
              f"追加输入：{a.get('title')}", a)
        a = items.get("caps.errors") or {}
        check(("（4.30）" if V430 else "（4.29.4）") in str(a.get("title")), f"报错识别：{a.get('title')}", a)
        a = items.get("caps.session") or {}
        check(("4.30 读「管理会话配置映射」" if V430 else "4.29.4 读「自定义规则」") in str(a.get("title")), f"会话开关：{a.get('title')}（WebUI 上的叫法）", a)
        nogo = [x.get("id") for x in items.values() if x.get("ref") and not x.get("go")]
        m1 = items.get("model.extract") or {}
        check(not nogo and (m1.get("go") or {}).get("kind") == "conf" and (m1.get("go") or {}).get("special") == "select_provider"
              and any(m.get("id") == "fake" for m in dd0.get("models") or []) and m1.get("first"),
              "（十一.2）体检每一条有 ref 的都带「去改」；「认它答应了什么在用对话模型」是新手先做、面板就地画选模型的下拉（带现有的模型）", (nogo, m1.get("go")))
        a, b = items.get("model.extract") or {}, items.get("model.speak") or {}
        check(a.get("status") == "info" and "对话模型" in str(a.get("title")) and "fake" in str(a.get("now"))
              and b.get("status") == "info" and "对话模型" in str(b.get("title")),
              "模型：认它答应了什么、提醒那句都留空 → 提示「在用对话模型」（十.1：没另选便宜模型不亮状态条；写着是哪个）", (a, b))
        dd = dj.get("data") or {}
        check(dd.get("headline") and isinstance(dd.get("peers"), dict) and "faq" not in dd and set(dd.get("summary") or {}) == {"error", "warn", "info", "ok", "skip"},
              "doctor 接口（十.2）：五级汇总、一句话状态、同类插件；不带整张常见问题表", {k: dd.get(k) for k in ("summary", "headline")})
        a = items.get("astrbot.output") or {}
        check(f"超过 {FORWARD} 字" in str(a.get("now")), "合并转发：体检写着这台 AstrBot 超过多少字转合并转发", a)
        before = {k: len(v) for k, v in model.calls.items()}
        got = await qq.ask_private(ADMIN, "/说到做到 体检", timeout=15)
        txt = "".join(s["text"] for s in got)
        replies.append(txt)
        check(got and "体检（AstrBot" in txt and "只读，没改任何设置" in txt, "私聊里 AstrBot 管理员发「/说到做到 体检」：能跑", txt[:300])
        check({k: len(v) for k, v in model.calls.items()} == before, "体检只读：没叫模型")
        check(not LEAKS(txt), "体检的回话里没有测试号码、名字、群名", LEAKS(txt))
        got = await qq.ask(GF, AMU, "/说到做到", at_bot=False)
        replies.append("".join(s["text"] for s in got))
        check(got and "提醒他开会" in replies[-1], "（顺带）阿木在群里看自己的：/说到做到", got)

        # ═════════ T 语音回复 / 文转图（promise-C1，e2e 第 2 轮）═════════
        print("\n[T（promise-C1）AstrBot 自带的语音回复（TTS）/ 文转图开着：发出去的是语音、图片，一个字都没有 → 照样认出它答应了什么]")
        await qq.close()
        host.stop()

        def voice_on(c):
            c["provider"] = [p for p in c["provider"] if p.get("id") != "fake_tts"] + [model.tts_provider("fake_tts")]
            c["provider_tts_settings"].update(enable=True, provider_id="fake_tts", dual_output=False, use_file_service=False,
                                             trigger_probability=1.0)
            c.update(t2i=True, t2i_strategy="local", t2i_word_threshold=T2I)  # 本地画图（不连外网）

        host.patch_cfg(voice_on)
        host.start()
        qq = fh.FakeQQ(SELF, host.ws_port, NAMES, GROUPS)
        await qq.connect()
        up = await host.wait_log("已启用", 2, 40)
        await asyncio.sleep(3)
        # 语音和文转图 AstrBot 一条回复只走一样（语音优先）：文转图那个群在会话里把语音关掉
        ui = f"napcat:GroupMessage:{GI}"
        if V430:
            cv = await host.session_rule(ui, "config_overrides", {"provider_tts_settings.enable": False})
        else:
            cv = await host.session_rule(ui, "session_service_config", {"tts_enabled": False})
        check(up and cv[0] == 200 and (cv[1] or {}).get("status") == "ok",
              "（准备）重启，打开语音回复（假的 OpenAI TTS）+ 文转图（本地画）；" + ("4.30 会话覆盖" if V430 else "4.29.4 会话管理")
              + "里给文转图那个群关掉语音", (up, cv))
        t0, n_tts = qq.mark(), len(model.calls["tts"])
        await qq.say(GV, AMU, "10分钟后提醒我收被子", at_bot=True)
        got = await qq.wait(lambda s: s["gid"] == GV, t0, timeout=25)
        said = [x["input"] for x in model.calls["tts"][n_tts:]]
        check(got and "record" in got[-1]["kinds"] and not "".join(s["text"] for s in got).strip()
              and any("10 分钟后提醒你收被子" in x for x in said),
              "语音回复：AstrBot 把「行 10 分钟后提醒你收被子」念成语音发出去（record 段、一个字都没有；假 TTS 收到的就是这句）", (got, said))
        st = await host.until(lambda s: task_of(s, "提醒他收被子"), 20)
        t = task_of(st, "提醒他收被子")
        check(t and t["status"] == "pending" and t.get("via") == "at",
              "语音里那句照样认出来、记进表（发送前先存下了要说的字），到点在群里 @ 他", t)
        await asyncio.sleep(1.5)
        t0, n_tts = qq.mark(), len(model.calls["tts"])
        await qq.say(GI, AMU, "画成图：10分钟后提醒我晒被子", at_bot=True)
        got = await qq.wait(lambda s: s["gid"] == GI, t0, timeout=25)
        check(got and "image" in got[-1]["kinds"] and "晒被子" not in "".join(s["text"] for s in got) and len(model.calls["tts"]) == n_tts,
              f"文转图：超过 {T2I} 个字的回复，AstrBot 在本地画成一张图发出去（image 段、没有字；这个群关了语音，没去念）", got)
        st = await host.until(lambda s: task_of(s, "提醒他晒被子"), 20)
        t = task_of(st, "提醒他晒被子")
        check(t and t["status"] == "pending", "图里的那句照样认出来、记进表", t)
        dj = await host.doctor(refresh=True)
        a = {x.get("id"): x for x in ((dj.get("data") or {}).get("items") or [])}.get("astrbot.output") or {}
        check(a.get("status") == "ok" and "语音回复" in str(a.get("now")) and "文转图" in str(a.get("now")),
              "体检写着语音回复、文转图开着（正常：认得出它说了什么）", a)
        t0 = qq.mark()
        await host.action(op="test_clock", offset=float(st.get("offset") or 0) + 11 * 60)
        await wait_for(lambda: {GV, GI} <= {s["gid"] for s in qq.since(t0) if str(AMU) in s["at"]}, 40)
        due = {s["gid"]: s for s in qq.since(t0) if str(AMU) in s["at"]}
        st = await host.until(lambda s: all((task_of(s, w) or {}).get("status") == "done" for w in ("提醒他收被子", "提醒他晒被子")), 15)
        check(GV in due and GI in due and all((task_of(st, w) or {}).get("status") == "done" for w in ("提醒他收被子", "提醒他晒被子")),
              "到点：两件都照常发了、前面 @ 他，记成做了", (due, [task_of(st, w) for w in ("提醒他收被子", "提醒他晒被子")]))

        # ═════════ S 流式输出（统一做法一.5 流式降级）═════════
        print("\n[S 流式输出开着：承诺照样记上（模型回完那一步兜底）、体检给一条建议、日志一个对话只说一次]")
        await qq.close()
        host.stop()

        def stream_on(c):
            c["provider_settings"].update(streaming_response=True)
            c["provider_tts_settings"]["enable"] = False  # T 节开的语音、文转图关回去：这一节只看流式
            c["t2i"] = False

        host.patch_cfg(stream_on)
        host.start()
        qq = fh.FakeQQ(SELF, host.ws_port, NAMES, GROUPS)
        await qq.connect()
        up = await host.wait_log("已启用", 3, 40)
        await asyncio.sleep(3)
        t0 = qq.mark()
        await qq.say(GT, AMU, "后天早上8点提醒我交报告", at_bot=True)
        await qq.wait(lambda s: s["gid"] == GT and "交报告" in s["text"], t0, timeout=20)
        await asyncio.sleep(1.5)
        stext = "".join(s["text"] for s in qq.since(t0, GT))
        check(up and "后天早上 8 点提醒你交报告" in stext, "（重启，打开流式输出）机器人照样回了（QQ 上按实时分段边生成边发）", stext)
        check(any(c["stream"] for c in model.calls["chat"] if "交报告" in c["user_all"]), "（对照）这一轮真是流式请求")
        st = await host.until(lambda s: task_of(s, "提醒他交报告"), 20)
        check((task_of(st, "提醒他交报告") or {}).get("status") == "pending", "承诺照样记上（发送前拿不到全文：从模型回完那一步的原文里认）",
              task_of(st, "提醒他交报告"))
        await asyncio.sleep(1.5)
        await qq.ask(GT, AMU, "在吗", timeout=12)
        await asyncio.sleep(1.5)
        dj = await host.doctor(refresh=True)
        items = {x.get("id"): x for x in ((dj.get("data") or {}).get("items") or [])}
        a = items.get("astrbot.streaming") or {}
        check(a.get("status") == "warn" and "流式输出" in str(a.get("title")) and (a.get("faq") or {}).get("q") == "说了去睡还在回",
              "体检报「流式输出」开着（建议：出厂是关的；认承诺改从模型原文里认），下面带常见问题「说了去睡还在回」", a)
        lines = [x for x in host.plugin_lines() if "流式输出开着" in x]
        check(len(lines) == 1, f"日志里「流式输出开着」一个对话一天只说一次（这个群两轮，{len(lines)} 行）", lines)

        # ═════════ 最后几条（固定）═════════
        print("\n[最后：开机日志、Traceback、隐私守护]")
        text = host.log_text()
        runs = fh.boot_runs(host.plugin_lines(text))
        ok, why = fh.boot_ok(runs)
        check(len(runs) == 3 and ok, f"开机日志（三次开机）里体检只写问题行（一条一行、不重复）+ 每遍一行汇总，没有「正常」的（{[len(r) for r in runs]} 行）",
              (why, runs[:1]))
        bad_tb = fh.real_tracebacks(text, expected=("Error code: 500 - 明天早上 8 点提醒你交作业，我去睡了",))
        check(not bad_tb, "整个过程 AstrBot 日志里没有 Traceback（D 节故意让模型 500、AstrBot 自己打的那段不算）", bad_tb[:1])
        extra = host.foreign_plugin_data()
        check(host.data_dir.is_dir() and (host.data_dir / "fishkit_mask_salt.txt").exists() and not extra,
              "（11-29）data/plugin_data 下只有本插件自己的目录（盐也在里面），没建 fatfish_common 之类别的目录或文件", extra)
        st0 = await host.state(full=False)
        dj = await host.doctor()
        sj = await host.spend()
        mine = host.plugin_lines()
        found = {"state": LEAKS(st0), "doctor": LEAKS(dj), "spend": LEAKS(sj), "replies": LEAKS("\n".join(replies)),
                 "log": sorted({y for x in mine for y in LEAKS(x)})}
        check(st0 and st0.get("full") is False and dj.get("status") == "ok" and sj.get("status") == "ok" and mine and not any(found.values()),
              f"隐私守护：不带 full 的 state / doctor / spend、{len(replies)} 条指令回复、本插件的 {len(mine)} 行日志里，测试号码、名字、群名一个都没有",
              (found, [x for x in mine if LEAKS(x)][:3]))
        await qq.close()
    finally:
        await host.close()
        await model.stop()
    sys.exit(R.finish(host.root, KEEP))


asyncio.run(main())
