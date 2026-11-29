#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
端到端测试（11-27 e2e 第 1 轮）：真 AstrBot（4.29.4 / 4.30.0b2）+ 这个插件 + 假 QQ + 假模型 —— 插件自己这一轮新加的那几样
  B（promise-07）花费页：今天抽取 / 到点那句的次数和 token 跟假模型真收到的对得上
  C（promise-11 + 体检权限）QQ 给的群身份：群管理员（sender.role=admin）在本群「/说到做到 全部」「/说到做到 叫醒」有效；
    名片写着「群主」的普通成员不行；「/说到做到 体检」群主能看、普通成员被拒；回话里没有号码；私聊里 AstrBot 管理员看得到全部（打码）
  D（promise-09）QQ 风控：到点发的时候连着两次 retcode 1200 + EventChecker → 整个号暂停主动发送（面板 / 体检看得到）→
    之后到点的事不叫模型、不发、改到暂停结束；面板两步解除以后马上恢复（暂停期间排到后面的那几件到点照发）
  F（promise-12 / C7）面板改时间（先回显再确认）/ 推迟 / 暂停 / 恢复 / 预览（不往群里发、不存草稿、算名额）；
    私聊「/说到做到 试 <编号>」两步确认
  G（promise-05）抽取模型对「那我先去睡了」那句故意 500：机器人说完面板马上就有这条约束、没 @ 的话马上被挡；抽取失败了也留着
  H（promise-C2）默认档被 @ 叫醒 → 10 分钟内没 @ 的照常接 → 拨钟过 10 分钟 → 接着睡（没 @ 的又被挡、面板显示接着睡）→
    再叫醒、面板「让它回来」→ 彻底结束（再过 10 分钟也不接着睡）
  E（promise-04）私聊「每两小时提醒我喝水」→ 记成每隔 2 小时；到点发了、夜里那一次顺延到早上 8 点；
    「连续 3 天每天晚上 9 点」第 3 次发完就做完了；群里「每 30 分钟」不记、下一轮告诉模型
  Z（promise-07）把抽取的每日上限改成 1（WebUI 保存那条路：存盘 + 热重载插件）→ 再答应一件不调抽取、记「到上限了」；
    改成 0 → 一次都不调，「我去睡了」照样按规则马上生效
  最后几条固定（统一做法五.2）：开机日志只有体检的问题行 + 汇总；日志里没有 Traceback；隐私守护 —— 不带 full 的 state / doctor / spend、
    指令回复（/说到做到、全部、叫醒、体检、试）、本插件自己的日志行里，搜不到测试用的号码、名字、群名
用法：python tests/e2e_ops.py [插件目录 默认上一层] [--keep] [--alone]（没有兄弟插件逻辑，--alone 照认、不影响）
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
SELF, ADMIN, AMU, XC, LW, AZ = 99999, 10001, 20002, 30003, 40004, 50005  # 号都是编的
GA, GB, GR, GR2 = 7201, 7202, 7203, 7204
NAMES = {SELF: "大肥鱼", ADMIN: "管理员", AMU: "阿木", XC: "小橙", LW: "老王", AZ: "阿珍"}
GROUPS = {GA: "午休摸鱼群", GB: "三楼饭搭子", GR: "周五桌游局", GR2: "露营装备群"}
LEAKS = fh.Leaks([SELF, ADMIN, AMU, XC, LW, AZ, *GROUPS], [n for k, n in NAMES.items() if k not in (SELF, ADMIN)] + list(GROUPS.values()))
RISK_MIN = 30  # 这台的 tasks.risk_pause_min：比宽限（60 分钟）短 → 暂停期间到点的事改到暂停结束（不是直接记成没做成）
R = fh.Results()
check = R.check


def bot_said(prompt):
    m = re.search(r"机器人回：「(.*?)」\n对方挂着的事", prompt, re.S)
    return m.group(1) if m else ""


def extract(req):
    """假的抽取模型：照机器人回的那句给 items"""
    bot = bot_said(req["last"])
    if "那我先去睡了" in bot:  # G：抽取故意出错（AstrBot 会重试几次，都是 500）
        return {"status": 500, "body": "fake extract down"}

    def task(what, when, quote, repeat=""):
        return {"type": "task", "what": what, "when": when, "repeat": repeat, "via": "", "quote": quote}

    items = []
    if "明天早上 8 点提醒你交作业" in bot:
        items = [task("提醒他交作业", "明天早上8点", "明天早上 8 点提醒你交作业")]
    elif "每两小时提醒你喝水" in bot:
        items = [task("提醒他喝水", "每两小时", "每两小时提醒你喝水", "每2小时")]
    elif "连续 3 天每天晚上 9 点提醒你吃药" in bot:
        items = [task("提醒他吃药", "连续3天每天晚上9点", "连续 3 天每天晚上 9 点提醒你吃药", "每天")]
    elif "每 30 分钟提醒你喝水" in bot:
        items = [task("提醒他喝水", "每30分钟", "每 30 分钟提醒你喝水", "每30分钟")]
    elif "每天早上 7 点提醒你吃早饭" in bot:
        items = [task("提醒他吃早饭", "每天早上7点", "每天早上 7 点提醒你吃早饭", "每天")]
    else:
        m = re.search(r"10 分钟后提醒你(\S+)", bot)
        if m:
            items = [task(f"提醒他{m.group(1)}", "10分钟后", f"10 分钟后提醒你{m.group(1)}")]
        elif "我去睡了" in bot:
            items = [{"type": "hold", "kind": "sleep", "minutes": None, "quote": "我去睡了"}]
    return {"text": json.dumps({"items": items}, ensure_ascii=False)}


def chat(req):
    u = req["user_all"]
    m = re.search(r"10分钟后提醒我(\S+)", u)
    if m:
        return f"行 10 分钟后提醒你{m.group(1)}"
    for key, out in (("明天早上8点提醒我交作业", "好 明天早上 8 点提醒你交作业"), ("每两小时提醒我喝水", "好 每两小时提醒你喝水"),
                     ("连续3天每天晚上9点提醒我吃药", "好 连续 3 天每天晚上 9 点提醒你吃药"), ("每30分钟提醒我喝水", "好 每 30 分钟提醒你喝水"),
                     ("每天早上7点提醒我吃早饭", "好 每天早上 7 点提醒你吃早饭"), ("我也要睡了", "那我先去睡了"), ("晚安", "我去睡了 晚安"),
                     ("醒醒", "醒了醒了")):
        if key in u:
            return out
    return f"收到第{len(model.calls['chat'])}句"


def speak(req):
    for key, out in (("交作业", "交作业的时间到啦"), ("喝水", "该喝水啦"), ("吃药", "该吃药啦"), ("收衣服", "该收衣服啦"), ("关窗", "该关窗啦"),
                     ("浇花", "该浇花啦"), ("吃早饭", "该吃早饭啦")):
        if key in req["last"]:
            return out
    return "到点啦"


def route(req):
    k = req["kind"]
    if k == "extract":
        return extract(req)
    if k == "speak":
        return speak(req)
    if k == "judge":
        return '{"bot": false, "mixed": false, "confidence": 85, "why": "真人"}'
    return chat(req)


model = fh.FakeModel(route)


def task_of(st, what, who=AMU, status=None):
    return next((t for t in (st.get("pending") or []) + (st.get("paused") or []) + (st.get("past") or [])
                 if t.get("what") == what and (who is None or t.get("who") == str(who)) and (status is None or t.get("status") == status)), None)


def holds_in(st, gid, key="live"):
    return [h for h in (st.get("holds") or {}).get(key) or [] if str(h.get("conv", "")).endswith(f":{gid}")]


def ev_texts(st):
    return [str(e.get("text") or "") for e in st.get("events") or []]


def setup_cfg(cfg):
    # G / H / Z：GA 开 AstrBot 自带的主动回复（概率 1 = 每句没 @ 的都接）—— 看约束期间没 @ 的是不是真的挡住
    cfg["provider_ltm_settings"]["active_reply"] = {"enable": True, "method": "possibility_reply", "possibility_reply": 1.0, "whitelist": [str(GA)]}


async def main():
    await model.start()
    host = fh.Host(SRC, model, "promise-ops", SELF, admins=[ADMIN],
                   test_env={"FATFISH_PROMISE_TEST": "1", "FATFISH_PROMISE_TEST_TICK": "1"})
    host.setup(setup_cfg, plugin_conf={"tasks": {"risk_pause_min": RISK_MIN}})
    host.start()
    replies = []  # 指令的回话（隐私守护最后一起搜）
    qq = fh.FakeQQ(SELF, host.ws_port, NAMES, GROUPS)
    qq.roles.update({(GB, XC): "admin", (GB, AZ): "owner"})
    off = [0.0]

    async def clock(target):
        ok = await host.set_clock(target)
        off[0] = float(target) - time.time()
        return ok

    async def dial(sec):
        """插件的钟往前拨 sec 秒（从上次拨到的地方算）"""
        off[0] += float(sec)
        code, _ = await host.action(op="test_clock", offset=off[0])
        return code == 200

    async def cmd(gid, uid, text, **kw):
        got = await qq.ask(gid, uid, text, at_bot=False, timeout=10, **kw)
        txt = "".join(s["text"] for s in got)
        replies.append(txt)
        return txt

    async def cmd_private(uid, text):
        got = await qq.ask_private(uid, text, timeout=12)
        txt = "".join(s["text"] for s in got)
        replies.append(txt)
        return txt

    try:
        await qq.connect()
        up = await host.wait_log("已启用", 1, 40)
        await asyncio.sleep(2)
        text = host.log_text()
        check(up and re.search(r"\[说到做到\] v\d+\.\d+\.\d+ 已启用", text) and "测试模式" in text and not fh.real_tracebacks(text),
              f"A AstrBot {VER or '?'} 起来了、插件加载了（测试模式能拨钟）、没有报错", text[-1500:])
        d0 = fh.bj_epoch(0, 10)  # 插件的「今天」：北京时间今天 10:00（账本按插件的时区分天，这一天里的次数好对）
        check(await clock(d0), "（准备）把插件的「现在几点」拨到今天 10:00")

        # ═════════ B 花费页（promise-07）═════════
        print("\n[B（promise-07）花费页：今天抽取 / 到点那句的次数和 token 对得上]")
        got = await qq.ask(GB, AMU, "明天早上8点提醒我交作业")
        st = await host.until(lambda s: task_of(s, "提醒他交作业"), 15)
        check(got and task_of(st, "提醒他交作业"), "（准备）答应了一件「明天早上 8 点提醒他交作业」", got)
        await qq.ask(GB, AMU, "今天天气不错")
        await asyncio.sleep(1.2)
        await qq.ask(GB, XC, "10分钟后提醒我喝水")
        st = await host.until(lambda s: task_of(s, "提醒他喝水", XC), 15)
        check(task_of(st, "提醒他喝水", XC), "（准备）又答应了一件「10 分钟后提醒他喝水」（小橙）")
        t0 = qq.mark()
        await dial(11 * 60)
        got = await qq.wait(lambda s: s["gid"] == GB and str(XC) in s["at"], t0, timeout=20)
        check(got and got[0]["text"].strip() == "该喝水啦", "（准备）到点了：叫模型写了一句、在群里 @ 小橙发了", got)
        await asyncio.sleep(2)
        sj = await host.spend()
        rows = {r["id"]: r for r in ((sj.get("data") or {}).get("rows") or [])}
        n_ex, n_sp = len(model.calls["extract"]), len(model.calls["speak"])
        ex, sp = rows.get("extract") or {}, rows.get("speak") or {}
        check(sj.get("status") == "ok" and n_ex >= 2 and ex.get("calls") == n_ex and (ex.get("today") or {}).get("calls") == n_ex,
              f"抽取：花费页今天 {ex.get('calls')} 次 = 假模型收到的 {n_ex} 次", ex.get("today"))
        check((ex.get("today") or {}).get("in") == 10 * n_ex and (ex.get("today") or {}).get("out") == 5 * n_ex
              and (ex.get("today") or {}).get("tok") == 15 * n_ex, "抽取的 token 跟模型回的用量对得上（每次输入 10、输出 5）", ex.get("today"))
        check(n_sp == 1 and sp.get("calls") == 1 and (sp.get("today") or {}).get("tok") == 15, f"到点那句：今天 {sp.get('calls')} 次、token 对得上",
              sp.get("today"))
        st = await host.state()
        check(((st.get("spend") or {}).get("extract") or {}).get("used") == n_ex, "面板 state 里的「今天抽取用了几次」也一样", (st.get("spend") or {}).get("extract"))

        # ═════════ C 群身份（promise-11）+ 体检权限 ═════════
        print("\n[C（promise-11）只认 QQ 给的群身份：群管理员在本群能看全部、能叫醒；名片写「群主」的普通人不行；体检群主能看、普通人被拒]")
        got = await qq.ask(GB, AMU, "晚安")
        st = await host.until(lambda s: holds_in(s, GB), 12)
        check(got and holds_in(st, GB), "（准备）机器人在这个群说了「我去睡了」：约束记上了", got)
        await asyncio.sleep(1.2)
        txt = await cmd(GB, LW, "/说到做到 叫醒", card="群主")
        st = await host.state()
        check("只有管理员" in txt and holds_in(st, GB), "名片写着「群主」的普通成员发「/说到做到 叫醒」：不行（约束还在）", txt)
        txt = await cmd(GB, LW, "/说到做到 全部", card="群主")
        check("只有管理员" in txt, "名片写着「群主」的普通成员看不了全部", txt)
        txt = await cmd(GB, LW, "/说到做到 体检", card="群主")
        check(txt.startswith("体检只给群主、群管理员和 AstrBot 管理员看"), "普通成员（名片写「群主」也一样）发「/说到做到 体检」：被拒", txt)
        txt = await cmd(GB, XC, "/说到做到 全部")
        check("这个群还没做的" in txt and "提醒他交作业" in txt and "阿*" in txt and "约束：睡觉" in txt and "别的群和私聊" not in txt,
              "群管理员（sender.role=admin）在本群看全部：本群的事和约束（名字打码，不给跨群的入口）", txt)
        txt = await cmd(GB, XC, "/说到做到 叫醒")
        st = await host.state()
        check("约束结束了" in txt and not holds_in(st, GB), "群管理员在本群「/说到做到 叫醒」：有效（约束结束了）", txt)
        before = {k: len(v) for k, v in model.calls.items()}
        txt = await cmd(GB, AZ, "/说到做到 体检")
        check("体检（AstrBot" in txt and "只读，没改任何设置" in txt, "群主（sender.role=owner）在本群发「/说到做到 体检」：能看", txt[:300])
        check({k: len(v) for k, v in model.calls.items()} == before, "体检只读：没叫模型")
        check(not LEAKS(txt), "体检回话里没有号码、名字、群名", LEAKS(txt))
        txt = await cmd_private(ADMIN, "/说到做到 全部")
        check("全部还没做的" in txt and "提醒他交作业" in txt and "人#" in txt and not LEAKS(txt),
              "私聊里 AstrBot 管理员看全部：在哪 / 给谁都打码", txt)

        # ═════════ D QQ 风控（promise-09）═════════
        print("\n[D（promise-09）QQ 风控：连着两次 1200 + EventChecker → 整号暂停主动发送；暂停期间到点的不叫模型、不发、改期；面板解除后恢复]")
        await qq.ask(GR, AMU, "10分钟后提醒我收衣服")
        st = await host.until(lambda s: task_of(s, "提醒他收衣服"), 15)
        check(task_of(st, "提醒他收衣服"), "（准备）记上了「10 分钟后提醒他收衣服」")
        qq.fail[GR] = "risk"
        n_sp = len(model.calls["speak"])
        await dial(11 * 60)
        ok = await host.until(lambda s: (task_of(s, "提醒他收衣服") or {}).get("tries"), 15)
        check((task_of(ok, "提醒他收衣服") or {}).get("tries") == 1 and [x for x in qq.send_tries if x[0] == GR and x[2] == "risk"],
              "（准备）到点去发：QQ 回 retcode 1200 + EventChecker（风控）", task_of(ok, "提醒他收衣服"))
        await asyncio.sleep(1)
        await dial(70)  # 1 分钟后重试
        st = await host.until(lambda s: any(float(r.get("until") or 0) > float(s.get("now") or 0) for r in s.get("risk") or []), 15)
        risk = [r for r in st.get("risk") or [] if float(r.get("until") or 0) > float(st.get("now") or 0)]
        check(risk and 25 * 60 <= float(risk[0]["until"]) - float(st["now"]) <= RISK_MIN * 60 + 60,
              f"10 分钟里被拦第 2 次 → 整个号暂停主动发消息 {RISK_MIN} 分钟（面板 state.risk 看得到，到 {risk[0].get('until_text') if risk else '?'}）", st.get("risk"))
        check(any("QQ 风控" in x and "暂停" in x for x in ev_texts(st)), "「最近发生的」里写着 QQ 风控、暂停到几点", ev_texts(st)[:3])
        t1 = task_of(st, "提醒他收衣服")
        check(t1 and t1["status"] == "pending" and len([x for x in model.calls["speak"][n_sp:] if "收衣服" in x["last"]]) == 1,
              "被拦的那件：留着、改到暂停结束再发（那句只叫模型写了 1 次）", t1)
        dj = await host.doctor(refresh=True)
        it = next((x for x in (dj.get("data") or {}).get("items") or [] if x.get("id") == "promise.send_fail"), {})
        check(it.get("status") == "warn" and "风控" in str(it.get("title")) and "暂停" in str(it.get("title")), "体检看得到「QQ 风控：主动发消息暂停着」", it)
        got = await qq.ask(GR2, XC, "10分钟后提醒我关窗")
        st = await host.until(lambda s: task_of(s, "提醒他关窗", XC), 15)
        check(got and task_of(st, "提醒他关窗", XC), "（准备）暂停期间另一个群照常聊天、答应了「10 分钟后提醒他关窗」（回话不受影响）", got)
        n_sp, n_try = len(model.calls["speak"]), len([x for x in qq.send_tries if x[0] == GR2])
        await dial(11 * 60)
        st = await host.until(lambda s: (task_of(s, "提醒他关窗", XC) or {}).get("tries"), 15)
        t2 = task_of(st, "提醒他关窗", XC)
        check(t2 and t2["status"] == "pending" and "风控" in str(t2.get("why") or ""), "暂停期间到点的那件：没做、改到暂停结束（原因写着风控）", t2)
        check(len(model.calls["speak"]) == n_sp and len([x for x in qq.send_tries if x[0] == GR2]) == n_try, "也没叫模型写、没往群里发")
        code, d = await host.action(op="risk_clear")
        dd = d.get("data") or {}
        check(code == 200 and dd.get("need_confirm") and "解除" in str(dd.get("text")), "面板「解除风控暂停」第一步：只回会解除哪个、暂停到几点（不改）", d)
        code, d = await host.action(op="risk_clear", confirm=True)
        st = d.get("data") or {}
        check(code == 200 and not any(float(r.get("until") or 0) > float(st.get("now") or 0) for r in st.get("risk") or []),
              "带确认再来一次：解除了（面板 state.risk 里没有在暂停的）", (d.get("message"), st.get("risk")))
        qq.fail.pop(GR, None)
        await qq.ask(GR2, AZ, "10分钟后提醒我浇花")
        st = await host.until(lambda s: task_of(s, "提醒他浇花", AZ), 15)
        t0 = qq.mark()
        await dial(11 * 60)
        got = await qq.wait(lambda s: s["gid"] == GR2 and str(AZ) in s["at"], t0, timeout=30)
        check(got and got[0]["text"].strip() == "该浇花啦", "解除以后马上恢复：新到点的那件照常发了（还没到原来暂停结束的点）", got)
        t0 = qq.mark()
        await dial(RISK_MIN * 60)
        got = await qq.wait(lambda s: s["gid"] == GR and str(AMU) in s["at"], t0, timeout=40)
        check(got and got[0]["text"].strip() == "该收衣服啦", "改期的那几件到点照发（重发的是第一次写好的那句）", got)
        st = await host.until(lambda s: (task_of(s, "提醒他关窗", XC) or {}).get("status") == "done", 40)
        check((task_of(st, "提醒他关窗", XC) or {}).get("status") == "done", "暂停期间排到后面的「提醒他关窗」也发了", task_of(st, "提醒他关窗", XC))

        # ═════════ F 面板改时间 / 推迟 / 暂停 / 预览（promise-12 / C7）═════════
        print("\n[F（promise-12 / C7）面板：改时间（先回显再确认）/ 推迟 / 暂停 / 恢复 / 预览；私聊「/说到做到 试」两步确认]")
        await qq.ask(GB, AMU, "每天早上7点提醒我吃早饭")
        st = await host.until(lambda s: task_of(s, "提醒他吃早饭"), 15)
        d1 = task_of(st, "提醒他吃早饭")
        check(d1 and d1.get("repeat") == "daily", "（准备）记上了每天早上 7 点「提醒他吃早饭」", d1)
        n, due0 = d1["n"], float(d1["due"])
        code, d = await host.action(op="edit", n=n, when="明天早上6点")
        dd = d.get("data") or {}
        st = await host.state()
        check(code == 200 and dd.get("need_confirm") and str(dd.get("echo", "")).endswith("06:00")
              and float((task_of(st, "提醒他吃早饭") or {}).get("due") or 0) == due0, "改时间第一步：只回显「= 明天 06:00」，没改", d)
        code, d = await host.action(op="edit", n=n, when="明天早上6点", confirm=True)
        st = d.get("data") or {}
        t = task_of(st, "提醒他吃早饭") or {}
        check(code == 200 and fh.bj_hm(t.get("due") or 0).endswith("06:00") and float(t["due"]) == float(dd.get("due") or 0),
              f"带确认再来一次：改到 {fh.bj_hm(t.get('due') or 0)}（跟回显的一样）", (d.get("message"), t.get("due")))
        due1 = float(t.get("due") or 0)
        code, d = await host.action(op="snooze", n=n, minutes=10)
        t = task_of(d.get("data") or {}, "提醒他吃早饭") or {}
        check(code == 200 and abs(float(t.get("due") or 0) - (due1 + 600)) < 2, "推迟 10 分钟：06:10", (d.get("message"), t.get("due")))
        code, d = await host.action(op="pause", n=n)
        t = task_of(d.get("data") or {}, "提醒他吃早饭") or {}
        check(code == 200 and t.get("status") == "paused", "暂停（重复的才能暂停）", (d.get("message"), t.get("status")))
        code, d = await host.action(op="resume", n=n)
        st = d.get("data") or {}
        t = task_of(st, "提醒他吃早饭") or {}
        check(code == 200 and t.get("status") == "pending" and float(t.get("due") or 0) > float(st.get("now") or 0), "恢复：接着排下一次", t)
        n_sp, t0 = len(model.calls["speak"]), qq.mark()
        pv0 = int((((await host.state()).get("spend") or {}).get("preview") or {}).get("used") or 0)
        code, d = await host.action(op="preview", n=n)
        dd = d.get("data") or {}
        check(code == 200 and dd.get("need_confirm") and dd.get("left") and len(model.calls["speak"]) == n_sp,
              f"预览第一步：只回「要叫一次模型（今天还能预览 {dd.get('left')} 次）」，没叫模型", d)
        code, d = await host.action(op="preview", n=n, confirm=True)
        pvw = (d.get("data") or {}).get("preview") or {}
        await asyncio.sleep(2)
        st = await host.state()
        pv1 = int(((st.get("spend") or {}).get("preview") or {}).get("used") or 0)
        check(code == 200 and pvw.get("ok") and pvw.get("text") == "该吃早饭啦" and len(model.calls["speak"]) == n_sp + 1,
              "带确认再来一次：叫模型写出了到点那句（面板里给看）", pvw)
        check(not qq.since(t0, GB), "预览不往群里发", qq.since(t0, GB))
        check(pv1 == pv0 + 1, f"预览算名额（今天预览 {pv0} → {pv1} 次，也算进到点那句的上限）", (st.get("spend") or {}).get("preview"))
        txt = await cmd_private(ADMIN, f"/说到做到 试 {n}")
        check(f"预览 #{n}" in txt and f"试 {n} 确认" in txt and len(model.calls["speak"]) == n_sp + 1,
              "私聊「/说到做到 试 <编号>」第一步：只说要叫一次模型、怎么确认（没叫模型）", txt)
        txt = await cmd_private(ADMIN, f"/说到做到 试 {n} 确认")
        check("该吃早饭啦" in txt and len(model.calls["speak"]) == n_sp + 2 and not qq.since(t0, GB), "带「确认」再发一次：回的是预览的那句（群里没发）", txt)
        code, _ = await host.action(op="cancel", n=n)
        await asyncio.sleep(0.5)
        saved = json.loads((host.data_dir / "promise.json").read_text(encoding="utf-8"))
        rec = next((x for x in saved.get("table", {}).get("tasks") or [] if x.get("n") == n), {})
        check(code == 200 and rec and "draft" not in rec, "预览不存草稿（存档里这件没有 draft；取消了也照样记着审计）", sorted(rec)[:30])
        check(any("预览了到点那句" in x for x in ev_texts(await host.state())), "「最近发生的」里有打码的审计：预览了到点那句（不发）")

        # ═════════ G 说完「那我先去睡了」马上生效（promise-05）═════════
        print("\n[G（promise-05）抽取对那句故意 500：机器人说完面板马上就有这条约束、没 @ 的马上被挡；抽取失败也留着]")
        got = await qq.ask(GA, AMU, "大家好")
        check(bool(got), "（准备）有人 @ 机器人：回了（这个群有了对话，自带的主动回复才接得上）", got)
        await asyncio.sleep(1.5)
        got = await qq.ask(GA, LW, "今天吃什么", at_bot=False)
        check(bool(got), "（对照）这个群开了自带的主动回复：没 @ 的话平时会接", got)
        await asyncio.sleep(1.5)
        n_ex = len(model.calls["extract"])
        got = await qq.ask(GA, AMU, "我也要睡了")
        st = await host.until(lambda s: holds_in(s, GA), 4)
        h = (holds_in(st, GA) or [{}])[0]
        check(got and "那我先去睡了" in got[-1]["text"] and h.get("kind") == "sleep" and "规则先认的" in str(h.get("plan")),
              "机器人说完「那我先去睡了」：面板马上就有这条约束（规则先认的，不等抽取）", (got, h))
        n_chat = len(model.calls["chat"])
        check(not await qq.ask(GA, LW, "有人吗", at_bot=False, timeout=4) and len(model.calls["chat"]) == n_chat,
              "没 @ 的话马上被挡（自带的主动回复也没叫模型）")
        ok = await host.wait_log("抽取没调成", 1, 60)
        st = await host.state()
        errs = [c for c in model.calls["extract"][n_ex:] if c.get("status") == 500]
        check(ok and errs and holds_in(st, GA) and holds_in(st, GA)[0].get("id") == h.get("id"),
              f"抽取那边 500（请求了 {len(errs)} 次）、没调成：先记上的那条照样留着", (len(errs), holds_in(st, GA)))
        code, _ = await host.action(op="end_hold", id=h.get("id"))
        check(code == 200, "（收尾）面板里让它回来")

        # ═════════ H 默认档：叫醒一次只是临时醒一会儿（promise-C2）═════════
        print("\n[H（promise-C2）被 @ 叫醒 → 10 分钟内照常 → 没人找接着睡 → 面板「让它回来」彻底结束]")
        await asyncio.sleep(1.5)
        got = await qq.ask(GA, AMU, "晚安")
        st = await host.until(lambda s: holds_in(s, GA), 10)
        check(got and holds_in(st, GA), "（准备）机器人说「我去睡了」：约束记上了", got)
        await asyncio.sleep(1.5)
        got = await qq.ask(GA, XC, "醒醒 有事找你")
        st = await host.until(lambda s: holds_in(s, GA, "awake"), 8)
        aw = holds_in(st, GA, "awake")
        check(got and aw and not holds_in(st, GA), "小橙 @ 它一次：醒了、回了（面板显示「临时醒着」）", (got, aw))
        await asyncio.sleep(1.5)
        got = await qq.ask(GA, LW, "现在呢", at_bot=False)
        check(bool(got), "临时醒着的 10 分钟里：没 @ 的照常接", got)
        await asyncio.sleep(1.5)
        await dial(11 * 60)
        st = await host.until(lambda s: holds_in(s, GA), 12)
        h2 = (holds_in(st, GA) or [{}])[0]
        check(h2.get("kind") == "sleep" and not holds_in(st, GA, "awake") and any("接着睡" in x for x in ev_texts(st)),
              "过了 10 分钟没人找：接着睡（面板又显示在睡、「最近发生的」写着接着睡）", (h2, ev_texts(st)[:3]))
        n_chat = len(model.calls["chat"])
        check(not await qq.ask(GA, LW, "又睡了吗", at_bot=False, timeout=4) and len(model.calls["chat"]) == n_chat, "接着睡以后：没 @ 的又被挡")
        await asyncio.sleep(1.2)
        got = await qq.ask(GA, XC, "醒醒 再找你一下")
        st = await host.until(lambda s: holds_in(s, GA, "awake"), 8)
        aw = holds_in(st, GA, "awake")
        check(got and aw, "又被 @ 叫醒（临时醒着）", aw)
        code, d = await host.action(op="end_awake", id=(aw or [{}])[0].get("id"))
        st = d.get("data") or {}
        check(code == 200 and d.get("status") == "ok" and not holds_in(st, GA, "awake") and not holds_in(st, GA), "面板「让它回来」：临时醒着结束", d.get("message"))
        await dial(11 * 60)
        await asyncio.sleep(3)
        st = await host.state()
        check(not holds_in(st, GA) and not holds_in(st, GA, "awake"), "再过 10 分钟也不会接着睡了（彻底结束）", holds_in(st, GA))
        await asyncio.sleep(1.2)
        got = await qq.ask(GA, LW, "真醒了吗", at_bot=False)
        check(bool(got), "没 @ 的照常接", got)

        # ═════════ E 每隔多久 / 连续几天 / 群里太密（promise-04）═════════
        print("\n[E（promise-04）每两小时（夜里顺延）、连续 3 天、群里每 30 分钟不记]")
        await clock(fh.bj_epoch(1, 20))  # 明天 20:00
        got = await qq.ask_private(AMU, "每两小时提醒我喝水")
        st = await host.until(lambda s: task_of(s, "提醒他喝水", AMU, "pending"), 15)
        iv = task_of(st, "提醒他喝水", AMU, "pending")
        check(got and iv and iv.get("repeat") == "interval" and iv.get("every") == 120 and fh.bj_hm(iv["due"]).endswith("22:00"),
              f"私聊「每两小时提醒我喝水」→ 记成每隔 2 小时（第一次 {fh.bj_hm(iv['due']) if iv else '?'}）", iv)
        t0 = qq.mark()
        await clock(fh.bj_epoch(1, 22, 0, 30))
        got = await qq.wait(lambda s: s["gid"] == 0 and s["uid"] == AMU, t0, timeout=20)
        st = await host.until(lambda s: (task_of(s, "提醒他喝水", AMU, "pending") or {}).get("due", 0) > fh.bj_epoch(1, 23), 15)
        iv = task_of(st, "提醒他喝水", AMU, "pending") or {}
        check(got and got[0]["text"] == "该喝水啦" and not got[0]["at"], "到点了：私聊发给他", got)
        check(fh.bj_hm(iv.get("due") or 0) == fh.bj_hm(fh.bj_epoch(2, 8)), f"下一次（00:00）落在夜里 → 顺延到早上 8 点（{fh.bj_hm(iv.get('due') or 0)}）", iv)
        if iv.get("n"):
            await host.action(op="cancel", n=iv["n"])
        got = await qq.ask_private(XC, "连续3天每天晚上9点提醒我吃药")
        st = await host.until(lambda s: task_of(s, "提醒他吃药", XC, "pending"), 15)
        c3 = task_of(st, "提醒他吃药", XC, "pending")
        check(got and c3 and c3.get("repeat") == "daily" and c3.get("left") == 3 and fh.bj_hm(c3["due"]).endswith("21:00"),
              "「连续 3 天每天晚上 9 点提醒我吃药」→ 每天、一共 3 次", c3)
        sent3, due3 = [], float((c3 or {}).get("due") or 0)  # 第一次是哪天 21:00（插件这会儿已经是 22 点多：从明天算起）
        for i in range(3):
            if i:
                await asyncio.sleep(21)  # 同一个地方两条至少隔 20 秒（真的钟）
            t0 = qq.mark()
            await clock(due3 + i * 86400 + 30)
            got = await qq.wait(lambda s: s["gid"] == 0 and s["uid"] == XC, t0, timeout=25)
            sent3.append(bool(got) and got[0]["text"] == "该吃药啦")
            await asyncio.sleep(1.5)
        st = await host.until(lambda s: (task_of(s, "提醒他吃药", XC) or {}).get("status") == "done", 15)
        c3 = task_of(st, "提醒他吃药", XC) or {}
        check(all(sent3) and c3.get("status") == "done", f"连着三天晚上 9 点各发了一次（{sent3}），第 3 次发完就做完了", c3)
        n_ex = len(model.calls["extract"])
        got = await qq.ask(GB, LW, "每30分钟提醒我喝水")
        await asyncio.sleep(3)
        st = await host.state()
        check(got and len(model.calls["extract"]) == n_ex + 1 and not task_of(st, "提醒他喝水", LW),
              "群里「每 30 分钟提醒我喝水」：抽了、但不记（群里最少每 60 分钟）", task_of(st, "提醒他喝水", LW))
        await asyncio.sleep(1.2)
        await qq.ask(GB, LW, "在吗")
        last = model.calls["chat"][-1]["last"] if model.calls["chat"] else ""
        check("没记上" in last and "60 分钟" in last, "下一轮告诉模型：你答应他的没记上（间隔太短）", last[-300:])

        # ═════════ Z 抽取的每日上限（promise-07，改配置 → 热重载）═════════
        print("\n[Z（promise-07）抽取每日上限改成 1 → 再答应一件不调抽取、记「到上限了」；改成 0 → 一次都不调，「我去睡了」照样马上生效]")
        n_up = host.log_text().count("已启用")
        code, d = await host.set_plugin_config({"extract": {"daily_max": 1}})
        up = await host.wait_log("已启用", n_up + 1, 40)
        check(code == 200 and (d or {}).get("status") == "ok" and up, "（准备）WebUI 保存配置：抽取每日上限 = 1（AstrBot 热重载了插件）", d)
        await asyncio.sleep(2)
        await clock(d0 + 3 * 3600)  # 回到「今天」（热重载以后插件的钟回到真的钟）：今天已经抽过好几次了
        n_ex = len(model.calls["extract"])
        got = await qq.ask(GB, AMU, "10分钟后提醒我吃药")
        st = await host.until(lambda s: any(x.get("cat") == "quota" for x in (s.get("rejects") or {}).get("recent") or []), 15)
        q = [x for x in (st.get("rejects") or {}).get("recent") or [] if x.get("cat") == "quota"]
        check(got and len(model.calls["extract"]) == n_ex and not task_of(st, "提醒他吃药") and q and "上限" in q[0].get("text", ""),
              "今天的抽取已经到上限：这句不调抽取、不进表，「没记上的」里写着到上限了", (len(model.calls["extract"]) - n_ex, q[:1]))
        txt = await cmd(GB, AMU, "/说到做到")
        check("没记上" in txt and "额度到了" in txt, "他自己发「/说到做到」：看得到最近没记上的和原因（抽取的额度到了）", txt)
        n_up = host.log_text().count("已启用")
        code, d = await host.set_plugin_config({"extract": {"daily_max": 0}})
        up = await host.wait_log("已启用", n_up + 1, 40)
        check(code == 200 and (d or {}).get("status") == "ok" and up, "（准备）抽取每日上限 = 0（不调抽取）", d)
        await asyncio.sleep(2)
        await clock(d0 + 3 * 3600 + 600)
        n_ex = len(model.calls["extract"])
        got = await qq.ask(GA, AMU, "晚安")
        st = await host.until(lambda s: holds_in(s, GA), 6)
        check(got and holds_in(st, GA) and len(model.calls["extract"]) == n_ex, "填了 0：一次都不调抽取，「我去睡了」照样按规则马上生效", (got, holds_in(st, GA)))
        n_chat = len(model.calls["chat"])
        check(not await qq.ask(GA, LW, "睡啦？", at_bot=False, timeout=4) and len(model.calls["chat"]) == n_chat, "没 @ 的照样被挡")
        st = await host.until(lambda s: any(x.get("cat") == "off" for x in (s.get("rejects") or {}).get("recent") or []), 8)
        check(any(x.get("cat") == "off" for x in (st.get("rejects") or {}).get("recent") or []), "「没记上的」里写着「上限填了 0：不调模型」")

        # ═════════ 最后几条（固定）═════════
        print("\n[最后：开机日志、Traceback、隐私守护]")
        text = host.log_text()
        runs = fh.boot_runs(host.plugin_lines(text))
        ok, why = fh.boot_ok(runs)
        check(len(runs) == 3 and ok, f"开机日志（开机 + 两次热重载）里体检只写问题行（一条一行、不重复）+ 每遍一行汇总，没有「正常」的（{[len(r) for r in runs]} 行）",
              (why, runs[:1]))
        bad_tb = fh.real_tracebacks(text, expected=("Error code: 500 - fake extract down",))
        check(not bad_tb, "整个过程 AstrBot 日志里没有 Traceback（G 节故意让抽取 500、AstrBot 自己打的那段不算）", bad_tb[:1])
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
