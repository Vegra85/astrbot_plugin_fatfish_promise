#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""指令单测（不用装 AstrBot）：python tests/test_cmd.py [插件目录 默认上一层]
测 core/cmd.py：/说到做到 看自己的、取消（只有本人或管理员）、管理员看全部、叫醒；
隐私：群里只列这个群的、不带 QQ 号；别人私聊里的事只在私聊里给管理员看；群里取消别处答应的不带内容。
第 5 节：传了打码器（fishkit 的 Masker，main.py 注入的那种）—— 群里「全部」名字只留第一个字，私聊「全部」写群# / 人# 编号；
第 6 节：群主 / 群管理员（group_admin）只管本群，别的群和私聊的动不了。不传 mask 的老写法（第 1 ~ 4 节）照旧过。
第 10 节（第 8 批 promise-13）：rejects 给了才多一行「最近没记上的」，不给时老输出一字不变；用法里管理员多一个「体检」。"""

import re
import sys
from datetime import datetime
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))


class _HideAstrBot:
    """这份单测按「没装 AstrBot」写：机器上装了 AstrBot（跑 e2e 的 venv）也藏起来，fishkit 只用标准库那一半"""

    def find_spec(self, name, path=None, target=None):
        if name == "astrbot" or name.startswith("astrbot."):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None


sys.meta_path.insert(0, _HideAstrBot())
import fishkit as fk  # noqa: E402
from core import clock as ck  # noqa: E402
from core import cmd as cm  # noqa: E402
from core.hold import Holds  # noqa: E402
from core.table import Table  # noqa: E402

RES = []
BJ = ck.BEIJING
G1 = "aiocqhttp:GroupMessage:7001"
G2 = "aiocqhttp:GroupMessage:7002"
AMU, XC, BOSS = "10001", "20002", "90009"  # 阿木、小橙、管理员（编的）
P_AMU = f"aiocqhttp:FriendMessage:{AMU}"
P_XC = f"aiocqhttp:FriendMessage:{XC}"
P_BOSS = f"aiocqhttp:FriendMessage:{BOSS}"
NOW = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()
QQ = re.compile(r"(?<!\d)\d{5}(?!\d)")


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


def fresh():
    tb = Table({}, BJ)
    hd = Holds({}, BJ)
    a, _ = tb.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", NOW + 3600, now=NOW)
    b, _ = tb.add_task(P_XC, P_XC, "private", XC, "小橙", "提醒他吃药", NOW + 7200, now=NOW)
    c, _ = tb.add_task(G2, G2, "group", XC, "小橙", "提醒他收快递", NOW + 5400, now=NOW)
    e, _ = tb.add_task(P_AMU, P_AMU, "private", AMU, "阿木", "提醒他看医生", NOW + 9000, now=NOW)
    return tb, hd, a, b, c, e


def run(tb, hd, conv, uid, op="", arg="", admin=False, name="", **kw):
    return cm.run(op, arg, table=tb, holds=hd, conv=conv, uid=uid, name=name or uid, admin=admin, now=NOW, tz=BJ, label="北京时间", **kw)


print("[1 管理员看全部：群里只列本群的，跨对话的只在私聊里]")
tb, hd, a, b, c, e = fresh()
txt, _ = run(tb, hd, G1, BOSS, "全部", admin=True)
check("提醒他交作业" in txt and "阿木" in txt, "群里：列出这个群的（谁、做什么）", txt)
check("吃药" not in txt and "看医生" not in txt and "收快递" not in txt, "回退检查：别人私聊里的、别的群的内容不贴进群", txt)
check(not QQ.search(txt) and "FriendMessage" not in txt, "群里的回话不带 QQ 号", txt)
check("请私聊我发 /说到做到 全部" in txt, "告诉管理员跨对话的要私聊看")
txt, _ = run(tb, hd, P_BOSS, BOSS, "全部", admin=True)
check(all(x in txt for x in ("交作业", "吃药", "收快递", "看医生")) and XC in txt and "私聊 20002" in txt, "私聊里：管理员看得到全部（带 QQ 号、在哪）", txt)
check(run(tb, hd, G1, XC, "全部")[0] == "只有管理员能看全部。" and run(tb, hd, P_XC, XC, "全部")[0] == "只有管理员能看全部。", "不是管理员：群里私聊里都看不了全部")

print("\n[2 看自己的]")
txt, _ = run(tb, hd, G1, AMU)
check("提醒他交作业" in txt and "看医生" not in txt, "回退检查：群里只列这个群答应他的（他私聊里的不贴进群）", txt)
check("别处" not in txt, "群里连「别处还有几件」都不说")
txt, _ = run(tb, hd, P_AMU, AMU)
check("交作业" in txt and "看医生" in txt, "私聊里：他自己在群里和私聊里的都列出来", txt)
txt, _ = run(tb, hd, G2, AMU)
check("机器人在这儿没有答应你" in txt and "交作业" not in txt, "A 群答应的不在 B 群列出来", txt)

print("\n[3 取消]")
txt, ev = run(tb, hd, G1, AMU, "取消", str(e["n"]))
check(e["status"] == "cancelled" and "看医生" not in txt and "别处答应的" in txt and ev, "回退检查：群里取消自己私聊里那件 → 取消了，回话不带内容", txt)
txt, _ = run(tb, hd, G1, AMU, "取消", str(c["n"]))
check(c["status"] == "pending" and "不是你的" in txt and "收快递" not in txt, "别人的取消不了（回话也不带内容）", txt)
txt, _ = run(tb, hd, G1, AMU, "取消", f"#{a['n']}")
check(a["status"] == "cancelled" and "提醒他交作业" in txt, "本群的：取消了、说是哪件")
txt, _ = run(tb, hd, G2, BOSS, "取消", str(c["n"]), admin=True)
check(c["status"] == "cancelled", "管理员能取消别人的")
check("没找到" in run(tb, hd, G1, AMU, "取消", "999")[0] and "没找到" in run(tb, hd, G1, AMU, "取消", "")[0], "编号不对 / 没写 → 没找到")

print("\n[4 叫醒 / 用法]")
hd.declare(G1, G1, "group", "sleep", "我去睡了", None, now=NOW)
hd.declare(G2, G2, "group", "lurk", "我潜了", None, now=NOW)
check(run(tb, hd, G1, AMU, "叫醒")[0] == "只有管理员能叫醒。" and hd.gone(G1, NOW), "不是管理员叫不醒")
txt, ev = run(tb, hd, G1, BOSS, "叫醒", admin=True)
check("1 条（去睡 / 少说这类）结束了" in txt and hd.gone(G1, NOW) is None and hd.gone(G2, NOW), "管理员叫醒：只结束这个群的", txt)
check("用法" in run(tb, hd, G1, AMU, "乱写")[0], "不认识的写法 → 用法")

print("\n[5 打码（main.py 注入 fishkit 的 Masker）：群里「全部」名字只留第一个字；私聊「全部」写群# / 人# 编号]")
MK = fk.Masker("cmd-test-salt")
RAW = re.compile(r"(?<!\d)(?:7001|7002|10001|20002|90009)(?!\d)")
tb, hd, a, b, c, e = fresh()
hd.declare(G1, G1, "group", "sleep", "我去睡了", None, now=NOW)
hd.declare(G2, G2, "group", "ignore", "不理你了小橙", None, who=XC, who_name="小橙", now=NOW)
txt, _ = run(tb, hd, G1, BOSS, "全部", admin=True, mask=MK)
check("提醒他交作业" in txt and "阿*" in txt and "阿木" not in txt, "群里「全部」：名字只留第一个字（阿*）", txt)
check(not RAW.search(txt) and "群#" not in txt and "人#" not in txt, "群里「全部」：不带号，也不写编号（群里本来只列本群的）", txt)
txt, _ = run(tb, hd, G2, BOSS, "全部", admin=True, mask=MK)
check("不理你了小*" in txt and "小橙" not in txt, "约束那一行：它说的话里那个人的名字也只留第一个字", txt)
txt, _ = run(tb, hd, P_BOSS, BOSS, "全部", admin=True, mask=MK)
check(all(x in txt for x in ("交作业", "吃药", "收快递", "看医生")), "私聊「全部」：照样列全", txt)
check(MK.where(G1) in txt and f"私聊 {MK.uid(XC)}" in txt and MK.uid(AMU) in txt and "群#" in txt and "人#" in txt,
      "私聊「全部」：在哪 / 给谁写成群# / 人# 编号（跟面板、日志同一套编号）", txt)
check(not RAW.search(txt) and not any(x in txt for x in ("阿木", "小橙", "FriendMessage", "GroupMessage")),
      "私聊「全部」：没有原号、没有名字、没有 umo 原文", txt)
check("说了就做到：" + MK.where(G1) in txt and "不理你了小*" in txt, "约束那几行也写编号、名字打码", txt)
txt, ev = run(tb, hd, G1, BOSS, "叫醒", admin=True, mask=MK)
check("1 条（去睡 / 少说这类）结束了" in txt and ev and MK.where(G1) in ev and not RAW.search(ev), "叫醒记进「最近发生的」那句：在哪、谁都打码", ev)
txt, ev = run(tb, hd, G1, AMU, "取消", str(a["n"]), mask=MK, name="阿木")
check(a["status"] == "cancelled" and ev and "阿*" in ev and "阿木" not in ev, "取消记进「最近发生的」那句：名字只留第一个字", ev)

print("\n[6 群主 / 群管理员（group_admin）：只管本群；别的群、私聊的动不了]")
LW = "30003"  # 老王：7001 的群管（编的）
P_LW = f"aiocqhttp:FriendMessage:{LW}"
tb, hd, a, b, c, e = fresh()
txt, _ = run(tb, hd, G1, LW, "全部", group_admin="群管理员")
check("提醒他交作业" in txt and not any(x in txt for x in ("收快递", "吃药", "看医生")), "本群群管看「全部」：只列本群的", txt)
check("请私聊我" not in txt, "不引群管去私聊看跨群的（那个只给 AstrBot 管理员）", txt)
check(run(tb, hd, G1, LW, "全部")[0] == "只有管理员能看全部。", "（对照）没有群身份的普通群友：看不了")
check(run(tb, hd, P_LW, LW, "全部", group_admin="群管理员")[0] == "只有管理员能看全部。", "私聊里没有群身份：传了 group_admin 也不算")
check("全部" in run(tb, hd, G1, LW, "乱写", group_admin=True)[0], "群管的用法里也有「全部 · 叫醒」")
txt, ev = run(tb, hd, G1, LW, "取消", str(c["n"]), group_admin="群管理员")
check(c["status"] == "pending" and "不是你的" in txt, "别的群的取消不了", txt)
txt, _ = run(tb, hd, G1, LW, "取消", str(e["n"]), group_admin="群管理员")
check(e["status"] == "pending" and "不是你的" in txt and "看医生" not in txt, "别人私聊里的取消不了（回话也不带内容）", txt)
txt, _ = run(tb, hd, P_LW, LW, "取消", str(b["n"]), group_admin="群管理员")
check(b["status"] == "pending" and "不是你的" in txt, "私聊里：群管动不了别人的", txt)
txt, ev = run(tb, hd, G1, LW, "取消", str(a["n"]), group_admin="群管理员", mask=MK, name="老王")
check(a["status"] == "cancelled" and "提醒他交作业" in txt, "本群群管能取消本群别人的", txt)
check(ev and "群管理员" in ev and "老*" in ev and "老王" not in ev, "记着是哪个群管取消的（打码）", ev)
hd.declare(G1, G1, "group", "sleep", "我去睡了", None, now=NOW)
hd.declare(G2, G2, "group", "lurk", "我潜了", None, now=NOW)
check(run(tb, hd, P_LW, LW, "叫醒", group_admin="群管理员")[0] == "只有管理员能叫醒。", "私聊里群管叫不醒")
txt, ev = run(tb, hd, G1, LW, "叫醒", group_admin="群主", mask=MK, name="老王")
check("1 条（去睡 / 少说这类）结束了" in txt and hd.gone(G1, NOW) is None and hd.gone(G2, NOW), "群主叫醒：只结束本群的（别的群照样潜着）", txt)
check(ev and "群主" in ev and "老*" in ev and not RAW.search(ev), "记着是群主谁叫醒的（打码）", ev)

print("\n[7 第 5 批：暂停着的照列、能取消；用法里的「试」；预览的回话（打码）]")
tb, hd, a, b, c, e = fresh()
dl, _ = tb.add_task(G1, G1, "group", AMU, "阿木", "每天提醒他喝水", NOW + 600, repeat="daily", now=NOW)
tb.pause(dl, NOW)
txt, _ = run(tb, hd, G1, AMU)
check(f"#{dl['n']}" in txt and "（暂停了）" in txt and f"#{a['n']}" in txt, "看自己的：暂停着的也列（标「暂停了」）", txt)
txt, _ = run(tb, hd, G1, BOSS, "全部", admin=True)
check(f"#{dl['n']}" in txt and "（暂停了）" in txt, "群里「全部」：暂停着的也列", txt)
txt, _ = run(tb, hd, P_BOSS, BOSS, "全部", admin=True, mask=MK)
check(f"#{dl['n']}" in txt and "（暂停了）" in txt and not RAW.search(txt), "私聊「全部」：暂停着的也列（打码照旧）", txt)
txt, ev = run(tb, hd, G1, AMU, "取消", str(dl["n"]))
check(dl["status"] == "cancelled" and "取消了" in txt and ev, "暂停着的能用指令取消", txt)
check("试 <编号>" in run(tb, hd, P_BOSS, BOSS, "乱写", admin=True)[0] and "试" not in run(tb, hd, G1, LW, "乱写", group_admin=True)[0],
      "AstrBot 管理员的用法里有「私聊里 /说到做到 试 <编号>」；群管的没有（只给 AstrBot 管理员）")
tb, hd, a, b, c, e = fresh()
RESOK = {"ok": True, "text": "阿木，交作业的时间到啦", "by": "模型写的", "way": "group", "notes": ["私聊发不了：他不是机器人的好友"],
         "model": "cheap", "persona": "猫娘", "persona_how": "resolve_selected_persona(4.29)", "history": 4}
txt = cm.preview_text(RESOK, a, NOW, BJ, MK, left=19)
check("到点会在群里 @ 他：阿*，交作业的时间到啦" in txt and MK.where(G1) in txt and "「阿*」" in txt and not RAW.search(txt) and "阿木" not in txt,
      "预览的回话：写出来的那句里他的名字只留第一个字、在哪是编号", txt)
check("模型 cheap · 人格 猫娘 · 带了最近 4 句聊天" in txt and "另外：私聊发不了" in txt and "今天还能预览 19 次" in txt,
      "写着用的模型 / 人格 / 带了几句聊天、预检查里看到的、今天还能预览几次", txt)
txt = cm.preview_text({"ok": False, "why": "到点会发不出去：机器人在这个群被禁言了", "notes": []}, a, NOW, BJ, MK)
check("没写成：到点会发不出去：机器人在这个群被禁言了" in txt and "模型" not in txt, "没写成的：说原因（预检查没过的没叫模型，不写模型那一行）", txt)
check("人格 不用人格" in cm.preview_text(dict(RESOK, persona="[%None]"), a, NOW, BJ, MK) and "人格 没有人格" in cm.preview_text(dict(RESOK, persona=None), a, NOW, BJ, MK)
      and "（系统提示）" in cm.preview_text(dict(RESOK, by="系统提示", text="（系统提示）到点了"), a, NOW, BJ, MK),
      "人格写法：[%None] = 不用人格；没有 = 没有人格；系统提示那句标出来")

print("\n[8 第 6 批（promise-C2）：默认档被叫醒以后临时醒着 —— 列表里写着，「叫醒」彻底结束]")
tb, hd, a, b, c, e = fresh()
hd.declare(G1, G1, "group", "sleep", "我去睡了", 120, now=NOW)
hd.gate(G1, "group", AMU, "阿木", True, False, False, "帮我看看这个", NOW)  # 阿木把它叫起来：临时醒着 10 分钟
txt, _ = run(tb, hd, G1, BOSS, "全部", admin=True, mask=MK)
check("临时醒着：睡觉「我去睡了」，再 10 分钟没人找就接着睡" in txt and not RAW.search(txt), "群里「全部」：写着临时醒着、再几分钟没人找就接着睡", txt)
txt, _ = run(tb, hd, P_BOSS, BOSS, "全部", admin=True, mask=MK)
check(f"{MK.where(G1)} 临时醒着：睡觉" in txt and not RAW.search(txt), "私聊「全部」：在哪写成编号", txt)
txt, _ = run(tb, hd, G1, AMU, mask=MK)
check("这里：临时醒着" in txt, "看自己的：这里临时醒着也写一句", txt)
txt, ev = run(tb, hd, G1, BOSS, "叫醒", admin=True, mask=MK)
check("1 条（去睡 / 少说这类）结束了" in txt and "不会再接着睡" in txt and hd.awake(G1, NOW) is None and ev, "管理员叫醒：临时醒着的那条彻底结束（不会再接着睡）", txt)
check(run(tb, hd, G1, BOSS, "叫醒", admin=True)[0] == "这里没有要叫醒的：它没说过去睡 / 少说这类话。", "再叫一次：没有了")

print("\n[9 第 7 批（promise-04 / 10）：每隔多久 / 还剩几次照写；插件停掉的写明原因]")
tb = Table({}, BJ)
hd = Holds({}, BJ)
w, _ = tb.add_task(G1, G1, "group", AMU, "阿木", "提醒他喝水", NOW + 3600, repeat="interval", every=120, left=3, now=NOW)
k, _ = tb.add_task(G1, G1, "group", AMU, "阿木", "每天提醒他打卡", NOW + 7200, repeat="daily", now=NOW)
tb.stop(k, "他不在这个群了", NOW)
txt, _ = run(tb, hd, G1, AMU)
check(f"#{w['n']} 今天 16:00 提醒他喝水（每 2 小时，还剩 3 次）" in txt and f"#{k['n']}" in txt and "（暂停了：他不在这个群了）" in txt,
      "看自己的：「每 2 小时，还剩 3 次」；插件停掉的写着「暂停了：他不在这个群了」", txt)

print("\n[10 第 8 批（promise-13）：rejects 给了才多一行「最近没记上的：……（原因）」；不给 / 给空的 → 老输出一字不变]")
tb = Table({}, BJ)
hd = Holds({}, BJ)
a, _ = tb.add_task(G1, G1, "group", AMU, "阿木", "提醒他交作业", NOW + 3600, now=NOW)
OLD = f"机器人答应你的事（北京时间，现在 15:00）：\n#{a['n']} 今天 16:00 提醒他交作业 → 群里 @\n取消：/说到做到 取消 <编号>"
txt, _ = run(tb, hd, G1, AMU)
check(txt == OLD and run(tb, hd, G1, AMU, rejects=[])[0] == OLD and run(tb, hd, G1, AMU, rejects=None)[0] == OLD,
      "不给 / 给空的 rejects：跟以前一字不差", txt)
RJ = [{"t": NOW - 600, "say": "好 几分钟后叫你起床", "why": "时间没看懂"}]
txt, ev = run(tb, hd, G1, AMU, rejects=RJ)
check(txt == OLD.replace("\n取消", "\n最近没记上的：今天 14:50「好 几分钟后叫你起床」（时间没看懂）\n取消") and ev is None,
      "给了：在挂着的事后面多一行（几点、它那句、为什么），别的一字不变", txt)
txt, _ = run(tb, hd, G1, AMU, rejects=[{"t": NOW - 4000 + i, "say": f"第{i}句", "why": "已满"} for i in range(5)])
check(txt.count("「第") == 3 and "「第4句」" in txt and "「第1句」" not in txt, "最多列 3 条（最近的那 3 条）", txt)
txt, _ = run(tb, hd, G2, AMU, rejects=RJ)
check(txt.startswith("机器人在这儿没有答应你、还没做的事。\n最近没记上的：") and not QQ.search(txt), "这儿没有挂着的事：也照样写这一行", txt)
txt, _ = run(tb, hd, G1, AMU, rejects=[{"t": NOW - 60, "say": "", "why": "抽取超时"}])
check("最近没记上的：今天 14:59（抽取超时）" in txt, "没有原话：只写几点和原因", txt)
check(run(tb, hd, G1, AMU, rejects=["乱写", 5])[0] == OLD, "给的不是一条条的：不加这一行")
check(run(tb, hd, G1, BOSS, "全部", admin=True, rejects=RJ)[0] == run(tb, hd, G1, BOSS, "全部", admin=True)[0]
      and "最近没记上" not in run(tb, hd, G1, BOSS, "全部", admin=True, rejects=RJ)[0], "别的指令（全部）不看 rejects")
check("/说到做到 体检" in run(tb, hd, G1, BOSS, "乱写", admin=True)[0] and "/说到做到 体检" in run(tb, hd, G1, LW, "乱写", group_admin=True)[0]
      and "体检" not in run(tb, hd, G1, AMU, "乱写")[0], "用法：管理员、群管的多一个「/说到做到 体检」，普通人的没有")

ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
