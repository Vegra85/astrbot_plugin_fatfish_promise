#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""承诺表单测（不用装 AstrBot）：python tests/test_table.py [插件目录 默认上一层]
测 core/table.py：记 / 去重 / 每人上限 / 每天上限 / 管理员不限、到点 / 重试 / 宽限 / 没做成 / 开机补不补、
重复的排下一次、欠着的道歉、没说时间的答应（它自己说做完了就结案，[8b]）、没记上的、谁看得到（私聊的不进群）、谁能改、
同一个地方隔 20 秒、AstrBot 自带的定时任务定了的怎么比时间（[8c]）。
还有 core/store.py：老写法（[12]）和注入 fishkit 原子写以后的每日 .bak、坏档用备份恢复、不是对象的也警告、只读、合并写（[13]）。
（第 5 批 promise-12）暂停 / 恢复重复的事（[14]：不到点、prune 留着、恢复排到下一次、能取消）、推迟 / 改时间的边界（[15]）。
（v0.3.0，统一做法十一.4）暂停到某个点、到点自己恢复（wake_paused）、推迟的撤销（unsnooze）（[20]）。"""

import asyncio
import json
import re
import shutil
import sys
import tempfile
from datetime import datetime, timedelta
from datetime import timezone as _tz
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
import fishkit as fk  # noqa: E402
from core import clock as ck  # noqa: E402
from core import store as stm  # noqa: E402
from core.store import Store  # noqa: E402
from core.table import Gap, Table, ref_num, same_thing, seen_in  # noqa: E402

RES = []
BJ = ck.BEIJING
G1 = "aiocqhttp:GroupMessage:7001"
G2 = "aiocqhttp:GroupMessage:7002"
AMU, XC, LW = "10001", "20002", "30003"  # 阿木、小橙、老王（编的）
P_AMU = f"aiocqhttp:FriendMessage:{AMU}"


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:600]}"))


def at(y, mo, d_, h, mi):
    return datetime(y, mo, d_, h, mi, tzinfo=BJ).timestamp()


NOW = at(2026, 11, 8, 21, 30)
H = 3600


def fresh(**conf):
    logs = []
    return Table({}, BJ, conf, logs.append), logs


def add(tb, who=AMU, what="提醒他交作业", due=NOW + H, conv=G1, now=NOW, **kw):
    kw.setdefault("by", who)
    return tb.add_task(conv, conv, "group" if "Group" in conv else "private", who, {"10001": "阿木"}.get(who, who), what, due, now=now, **kw)


print("[1 记一件]")
tb, logs = fresh()
t, why = add(tb, say="好 明天早上8点提醒你", ask="明天早上8点提醒我交作业")
check(t and why == "" and t["n"] == 1 and t["status"] == "pending" and t["kind"] == "task", "记上了：编号 1、等着")
check(t["who"] == AMU and t["conv"] == G1 and t["via"] == "at" and t["scene"] == "group", "谁、在哪、群里 @ 他")
check(t["say"] == "好 明天早上8点提醒你" and t["ask"] == "明天早上8点提醒我交作业", "原话出处（它说的、他说的）都记着")
check(any("记下 #1" in x for x in logs), "日志写了一行", logs)
check(add(tb, who="", what="x")[0] is None and add(tb, what="")[0] is None, "不知道给谁 / 做什么 → 不记")
check(add(tb, due=None)[1] == "时间没看懂" and add(tb, due=NOW - 600)[1] == "那个时间已经过了", "没时间 / 时间过了 → 不记，带原因")

print("\n[2 去重：同一个人、同一个对话、10 分钟以内 → 同一件（只更新说法）]")
t2, why2 = add(tb, due=NOW + H + 300, what="提醒他交作业")
check(t2 is t and why2 == "dup" and len(tb.pending()) == 1, "同一件事说第二遍（时间差 5 分钟）→ 还是那一件，表里只有 1 件", len(tb.pending()))
tb, _ = fresh()
up, _ = add(tb, what="提醒他起床", due=NOW + 10 * H, say="好 明早8点提醒你起床")
up2, why = add(tb, what="叫他起床", due=NOW + 10 * H, say="行 叫你起床")
check(up2 is up and why == "dup" and len(tb.pending()) == 1, "回退检查：「提醒他起床」「叫他起床」同一时刻 → 同一件（不会到点 @ 他两次）", [x["what"] for x in tb.pending()])
up3, _ = add(tb, what="叫他起床", due=NOW + 10 * H + 240, say="记着呢 明早8点叫你", ask="别忘了啊")
check(up3 is up and len(tb.pending()) == 1 and up["say"] == "记着呢 明早8点叫你" and up["ask"] == "别忘了啊",
      "回退检查：机器人复述「记着呢 明早8点叫你」→ 不新增，说法更新成最新的", up)
add(tb, what="叫他起床去上第一节数学课", due=NOW + 10 * H)
check(up["what"] == "叫他起床去上第一节数学课" and len(tb.pending()) == 1, "新说法更具体：换上（还是那一件）", up["what"])
add(tb, what="起床", due=NOW + 10 * H)
check(up["what"] == "叫他起床去上第一节数学课", "新说法更笼统：留着原来那个")
t3, _ = add(tb, due=NOW + 10 * H + 1200, what="叫他起床")
check(t3 is not up and len(tb.pending()) == 2, "时间差 20 分钟 → 算两件")
t5, _ = add(tb, who=XC, due=NOW + 10 * H, what="叫他起床")
check(t5 is not up, "同一时刻、别的人 → 各算各的")
t6, _ = add(tb, due=NOW + 10 * H, what="叫他起床", conv=G2)
check(t6 is not up, "同一时刻、别的群 → 各算各的")
t7, _ = add(tb, due=NOW + 10 * H + 60, what="每天叫他起床", repeat="daily")
check(t7 is not up and t7["repeat"] == "daily", "一个是每天的、一个是一次的 → 各算各的（不把每天那串吞掉）")
check(same_thing("提醒他交作业", "提醒他交作业。") and same_thing("提醒他交数学作业", "交数学作业") and not same_thing("喝水", "吃饭"), "同一件事的认法")

print("\n[3 每人上限 / 每天上限 / 管理员不限]")
tb, _ = fresh(max_pending=5, max_daily=10)
for i in range(5):
    add(tb, what=f"第{i}件", due=NOW + H * (i + 1))
t6, why6 = add(tb, what="第6件", due=NOW + 9 * H)
check(t6 is None and "5 件" in why6, "回退检查：同时挂着 5 件 → 第 6 件记不上，原因写明满了", why6)
st = tb.state_for(AMU, G1, NOW)
check(st["full"] == 5, "状态里写着他满了")
t7, _ = add(tb, what="第6件", due=NOW + 9 * H, admin=True)
check(t7 is not None, "管理员不限")
tb2, _ = fresh(max_pending=5, admin_unlimited=False)
for i in range(5):
    add(tb2, what=f"第{i}件", due=NOW + H * (i + 1), admin=True)
check(add(tb2, what="再一件", due=NOW + 9 * H, admin=True)[0] is None, "配置成管理员也限 → 管理员也记不上")
tb3, _ = fresh(max_pending=50, max_daily=3)
for i in range(3):
    x, _ = add(tb3, what=f"件{i}", due=NOW + H * (i + 1))
    tb3.cancel(x, "测试", NOW)  # 取消了也算今天加过的
t8, why8 = add(tb3, what="第4件", due=NOW + 9 * H)
check(t8 is None and "今天" in why8, "每天新加 3 件的上限（取消的也算）→ 第 4 件记不上", why8)
check(add(tb3, what="第4件", due=NOW + 9 * H, now=at(2026, 11, 9, 0, 1))[0] is not None, "过了零点（北京时间）换天 → 又能加")
t9, _ = add(tb3, who=XC, by=AMU, what="替小橙定的", due=NOW + 9 * H, now=at(2026, 11, 9, 0, 2))
check(t9 is not None and t9["by"] == AMU and t9["who"] == XC, "替别人定的：按让它定的人算名额")
tbp, _ = fresh(max_pending=1)
add(tbp, what="一件")
check(tbp.add_task(G1, G1, "group", AMU, "阿木", "面板加的", NOW + 2 * H, now=NOW, src="panel")[0] is not None, "面板加的不限")

print("\n[4 到点 / 重试 / 宽限 / 没做成]")
tb, logs = fresh(grace_min=60)
t, _ = add(tb, due=NOW + 60)
check(tb.due_now(NOW) == [], "没到点：不做")
check(tb.due_now(NOW + 61) == [t], "到点了：该做")
r = tb.failed(t, "QQ 没连上", NOW + 61)
check(r == "retry" and t["tries"] == 1 and t["status"] == "pending", "宽限内没发出去 → 过一会儿再试")
check(tb.due_now(NOW + 90) == [] and tb.due_now(NOW + 125) == [t], "隔 1 分钟才再试")
tb.failed(t, "QQ 拒收了", NOW + 125)
check(tb.due_now(NOW + 125 + 110) == [] and tb.due_now(NOW + 125 + 121) == [t], "第二次没成：隔 2 分钟")
tb.done(t, "到点啦", NOW + 600)
check(t["status"] == "done" and t["hist"][-1]["ok"] and t["hist"][-1]["late"] == 540, "补上了 → 做了，记着晚了多久")
t, _ = add(tb, due=NOW + 60, what="提醒他关火")
r = tb.failed(t, "群里被禁言了", NOW + 60 + 3700)
check(r == "missed" and t["status"] == "missed" and t["apology"] == "owed" and t["apo_why"] == "群里被禁言了", "晚过宽限 → 没做成，欠一个道歉，原因记着")
check(tb.due_now(NOW + 9 * H) == [], "没做成的不再去做")
tb.d["tasks"][-1]["status"] = "pending"
tb.d["tasks"][-1]["apology"] = ""
check(tb.overdue(t, NOW + 60 + 3601) and not tb.overdue(t, NOW + 60 + 3500), "宽限按配置的 60 分钟算")

print("\n[5 开机：过点很久的不补]")
tb, _ = fresh(grace_min=60)
old, _ = add(tb, what="很久以前的", due=NOW + 60)
near, _ = add(tb, what="刚过点的", due=NOW + 60 + 900)
fut, _ = add(tb, what="还没到的", due=NOW + 9 * H)
gone = tb.sweep(NOW + 60 + 900 + 70 * 60)  # 开机时：第一件晚了 85 分钟、第二件晚了 70 分钟 —— 都晚过 1 小时
check([x["what"] for x in gone] == ["很久以前的", "刚过点的"], "开机时晚过 1 小时的：不补，直接记成没做成", [x["what"] for x in gone])
check(old["status"] == "missed" and old["apology"] == "owed" and "没开着" in old["apo_why"] and fut["status"] == "pending", "原因写的是那会儿机器人没开着；还没到的不动")
tb, _ = fresh(grace_min=60)
a1, _ = add(tb, what="晚了40分钟的", due=NOW + 60)
check(tb.sweep(NOW + 60 + 40 * 60) == [] and tb.due_now(NOW + 60 + 40 * 60) == [a1], "开机时晚了 40 分钟（宽限内）→ 不记没做成，照常去补")
check("没开着" in a1.get("late_why", ""), "补的时候知道晚了是因为机器人没开着")
tb.failed(a1, "QQ 没连上", NOW + 60 + 41 * 60, offline=True)
check(a1["late_why"].startswith("到点那会儿机器人没开着") and tb.due_now(NOW + 60 + 41 * 60 + 16) == [a1],
      "开机时 QQ 还没连上：晚的原因还是第一个（没开着），15 秒后就再试（不用等 1 分钟）")
tb.done(a1, "补上了", NOW + 60 + 42 * 60)
check(a1["late_why"] == "" and a1["status"] == "done", "补上以后清掉")
a2, _ = add(tb, what="刚到点的", due=NOW + 6 * H)
tb.sweep(NOW + 6 * H + 20)
check(not a2.get("late_why"), "开机时才过点 20 秒的：不算「机器人没开着」")
tb.failed(a2, "他不是机器人的 QQ 好友（私聊发不过去）", NOW + 6 * H + 30, final=True)
check("好友" in a2["apo_why"], "明确发不了的：道歉的原因写这次的（不是好友），不写更早的")

print("\n[5b 发不出去：越隔越久、写好的那句只写一次、明确发不了的不再试、日志不刷屏]")
tb, logs = fresh(grace_min=60)
t, _ = add(tb, what="提醒他关火", due=NOW + 60)
tries, now = 0, NOW + 60
while t["status"] == "pending" and now < NOW + 3 * H:
    if tb.due_now(now) == [t]:
        tb.failed(t, "QQ 拒收了", now)
        tries += 1
    now += 5
check(t["status"] == "missed" and tries <= 9, f"回退检查：1 小时宽限里发不出去只试了 {tries} 次（1、2、5、10 分钟……；以前每分钟一次、60 次）", tries)
fails = [x for x in logs if "#" + str(t["n"]) in x and "没做成" in x]
check(len(fails) == 2, f"回退检查：同一个原因的日志只记第一次（+ 最后记成没做成那一行），不是每次一行（{len(fails)} 行）", fails)
tb, _ = fresh(grace_min=60)
t, _ = add(tb, what="提醒他关火", due=NOW + 60)
tries, now = 0, NOW + 60
while t["status"] == "pending" and now < NOW + 3 * H:
    if tb.due_now(now) == [t]:
        tb.failed(t, "QQ 没连上", now, offline=True)
        tries += 1
    now += 5
check(tries <= 12, f"QQ 一直没连上：先密后疏（15 秒、30 秒、1、2、5、10 分钟……），一小时 {tries} 次", tries)
tb, _ = fresh(grace_min=60)
t, _ = add(tb, what="提醒他关火", due=NOW + 60)
tb.save_draft(t, "关火啦", "模型写的")
check(Table.draft(t) == ("关火啦", "模型写的"), "写好的那句存在这件事上（重试只重发）")
tb.failed(t, "QQ 拒收了", NOW + 70)
check(Table.draft(t) == ("关火啦", "模型写的"), "没发出去：写好的还在")
tb.edit(t, due=NOW + 2 * H, now=NOW + 80)
check(Table.draft(t) is None, "改了时间：上次写的那句不能再用")
tb.save_draft(t, "关火啦", "模型写的")
tb.done(t, "关火啦", NOW + 2 * H)
check(Table.draft(t) is None and "draft" not in t, "做完了清掉")
d2, _ = add(tb, what="每天提醒他吃药", due=NOW + 3 * H, repeat="daily")
tb.save_draft(d2, "该吃药了", "模型写的")
tb.failed(d2, "x", NOW + 5 * H, final=True)
check(Table.draft(d2) is None, "每天的：这一次没做成，下一次重新写")
t, _ = add(tb, what="提醒他喝水", due=NOW + 4 * H)
check(tb.failed(t, "他不是机器人的 QQ 好友（私聊发不过去）", NOW + 4 * H, final=True) == "missed" and t["status"] == "missed"
      and t["apology"] == "owed" and "好友" in t["apo_why"], "回退检查：明确发不了（不是好友）→ 直接记成没做成，不再试")
t, _ = add(tb, what="提醒他喝口水", due=NOW + 5 * H)
check(tb.failed(t, "机器人在这个群被禁言了", NOW + 5 * H, retry_at=NOW + 5 * H + 900) == "retry" and t["next_try"] == NOW + 5 * H + 900
      and tb.due_now(NOW + 5 * H + 600) == [], "禁言 15 分钟后解：到点再发一次，中间不试")
t, _ = add(tb, what="提醒他喝杯水", due=NOW + 6 * H)
check(tb.failed(t, "机器人在这个群被禁言了", NOW + 6 * H, retry_at=NOW + 9 * H) == "missed", "禁言要过了宽限才解：直接记成没做成")

print("\n[6 重复的]")
tb, _ = fresh()
dl, _ = add(tb, what="催他睡觉", due=at(2026, 11, 8, 23, 0), repeat="daily")
tb.done(dl, "该睡了", at(2026, 11, 8, 23, 0))
check(dl["status"] == "pending" and ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-09 23:00", "每天的：做完排到明天同一时间")
r = tb.failed(dl, "QQ 没连上", at(2026, 11, 10, 1, 0))
check(r == "missed" and dl["status"] == "pending" and dl["apology"] == "owed" and ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-10 23:00",
      "每天的：这一次没做成 → 欠道歉，下一次照常排")
wk, _ = add(tb, what="周末也不叫", due=at(2026, 11, 14, 7, 0), repeat="weekdays", now=at(2026, 11, 13, 22, 0))
check(ck.fmt(wk["due"], BJ, "%a %H:%M") == "Mon 07:00", "工作日的第一次落在周六 → 顺延到周一")
mo, _ = add(tb, what="交房租", due=at(2026, 11, 30, 9, 0), repeat="monthly", dom=31)
check(mo["dom"] == 31, "每月的记着原来是几号")

print("\n[7 每轮的状态：答应过他的 / 别处的 / 刚做的 / 道歉 / 没记上的]")
tb, _ = fresh()
a, _ = add(tb, what="提醒他交作业", due=NOW + 2 * H)
b, _ = add(tb, what="私聊里答应的", due=NOW + 3 * H, conv=P_AMU)
c, _ = add(tb, what="二群里答应的", due=NOW + 4 * H, conv=G2)
st = tb.state_for(AMU, G1, NOW)
check([x["n"] for x in st["here"]] == [a["n"]] and st["elsewhere"] == 2, "群 1 里：只给看群 1 的；私聊的、群 2 的只说有几件（不带内容）", st)
st = tb.state_for(AMU, P_AMU, NOW)
check(sorted(x["n"] for x in st["here"]) == sorted([a["n"], b["n"], c["n"]]), "私聊里：私聊的和群里的都给看（群里的大家本来就看得到）")
check(seen_in(G1, P_AMU) and not seen_in(P_AMU, G1) and not seen_in(G2, G1), "谁看得到：群→私聊可以；私聊→群、A 群→B 群不行")
check(tb.state_for(XC, G1, NOW)["here"] == [], "别人的不给看")
tb.done(a, "交作业啦", NOW + 2 * H)
st = tb.state_for(AMU, G1, NOW + 2 * H + 600)
check([x["n"] for x in st["done"]] == [a["n"]], "两小时内做过的：告诉它不用再做一遍")
check(tb.state_for(AMU, G1, NOW + 5 * H)["done"] == [], "过了两小时不提")
x, _ = add(tb, what="提醒他关火", due=NOW + 60)
tb.failed(x, "QQ 没连上", NOW + 2 * H, final=True)
st = tb.state_for(AMU, G1, NOW + 2 * H)
check([y["n"] for y in st["apology"]] == [x["n"]], "没做成的：给「欠着一个道歉」的状态")
check(tb.state_for(AMU, G2, NOW + 2 * H)["apology"] == [], "群 1 的道歉不进群 2")
tb.consume(AMU, {"apo": [x["n"]]}, NOW + 2 * H + 10)
check(x["apology"] == "told" and tb.state_for(AMU, G1, NOW + 3 * H)["apology"] == [], "回退检查：它说过一次以后不再提（只算这一轮真给它看过的）")
tb.consume(AMU, {"apo": [999]}, NOW)
n1 = tb.note(AMU, G1, "你答应他的「每天提醒他早睡」没记上：满了", NOW)
n2 = tb.note(AMU, P_AMU, "私聊里没记上的", NOW)
st = tb.state_for(AMU, G1, NOW)
check([y["id"] for y in st["notes"]] == [n1["id"]], "没记上的：在哪答应的就在哪说（私聊的不进群）")
tb.consume(AMU, {"notes": [n1["id"]]}, NOW)
check(tb.state_for(AMU, G1, NOW)["notes"] == [] and len(tb.d["notes"]) == 1, "说过一次就拿掉，别处的留着")
for i in range(6):
    tb.note(XC, G1, f"第{i}条", NOW)
check(len([y for y in tb.d["notes"] if y["uid"] == XC]) == 4, "没记上的每人最多留 4 条")

print("\n[8 没说时间的答应]")
tb, _ = fresh(promise_after_min=30, promise_gap_min=90, promise_shows=3, promise_days=3)
p, why = tb.add_promise(G1, G1, "group", AMU, "阿木", "帮他查明天的天气", "等会帮你查", "明天天气怎么样", NOW)
check(p and p["kind"] == "promise" and p["due"] is None and why == "", "记上了（没有时间）")
check(tb.add_promise(G1, G1, "group", AMU, "阿木", "帮他查明天的天气", now=NOW + 60)[1] == "dup", "同一件不重复记")
check(tb.due_now(NOW + 9 * H) == [], "没说时间的不会到点去做")
check(tb.state_for(AMU, G1, NOW + 600)["promises"] == [], "刚答应完的那段聊天里不提（30 分钟内）")
st = tb.state_for(AMU, G1, NOW + 40 * 60)
check([y["n"] for y in st["promises"]] == [p["n"]], "过了 30 分钟他再来：提一下")
tb.consume(AMU, {"prom": [p["n"]]}, NOW + 40 * 60)
check(tb.state_for(AMU, G1, NOW + 60 * 60)["promises"] == [] and tb.state_for(AMU, G1, NOW + 131 * 60)["promises"] != [], "提过一次隔 90 分钟才再提")
tb.consume(AMU, {"prom": [p["n"]]}, NOW + 131 * 60)
tb.consume(AMU, {"prom": [p["n"]]}, NOW + 240 * 60)
tb.prune(NOW + 241 * 60)
check(p["status"] == "expired", "提满 3 次 → 过期")
q, _ = tb.add_promise(G1, G1, "group", AMU, "阿木", "回头唱给他听", now=NOW)
tb.prune(NOW + 4 * 86400)
check(q["status"] == "expired", "挂满 3 天 → 过期")
tb, _ = fresh(promise_max=5)
ps = [tb.add_promise(G1, G1, "group", AMU, "阿木", f"答应的第{i}件事情", now=NOW + i)[0] for i in range(7)]
check(len(tb.pending("promise", who=AMU)) == 5 and ps[0]["status"] == "expired", "同一个人挂太多：丢最早的，最多 5 件")
check(tb.mine(AMU, G1)[0]["kind"] == "promise", "没说时间的也有编号，能取消")

print("\n[8b 没说时间的答应：它自己说做完了（promise-06，done by='said'）]")
tb, logs = fresh(promise_after_min=30, promise_gap_min=90)
p, _ = tb.add_promise(G1, G1, "group", AMU, "阿木", "帮他查明天的天气", "等会帮你查", "明天天气怎么样", NOW)
q, _ = tb.add_promise(G1, G1, "group", AMU, "阿木", "回头唱给他听", now=NOW)
check([y["n"] for y in tb.state_for(AMU, G1, NOW + 40 * 60)["promises"]] == [p["n"], q["n"]], "（准备）过了 30 分钟：两件都会提")
tb.done(p, "查到了，明天是晴天", NOW + 5 * 60, by="said")
st = tb.state_for(AMU, G1, NOW + 40 * 60)
check(p["status"] == "done" and [y["n"] for y in st["promises"]] == [q["n"]],
      "回退检查：它当场说了「查到了」→ 结案，之后不再出现在给模型的状态里（老的照样隔 90 分钟提一次、提满 3 次 / 3 天才过期）", st["promises"])
check(p["hist"][-1]["ok"] and p["hist"][-1]["by"] == "said" and p["hist"][-1]["text"] == "查到了，明天是晴天" and p["hist"][-1]["late"] == 0,
      "记了一笔：谁说做完的（said）、它当时说的那句", p["hist"])
check(st["done"] == [] and tb.due_now(NOW + 9 * H) == [], "没说时间的答应结案了：不算「刚做过的到点的事」、也不会到点去做")
check(p not in tb.mine(AMU, G1) and tb.counts(NOW + 600)["promises"] == 1, "结了案就不在他挂着的编号里；挂着的没说时间的答应剩 1 件")
v = tb.view(p, NOW + 600)
check(v["status_text"] == "做了（它自己说做完了）" and tb.view(q, NOW + 600)["status_text"] == "等着",
      "面板上写「做了（它自己说做完了）」（面板打的勾、到点做的照旧写「做了」）", v["status_text"])
tb.prune(NOW + 4 * 86400)
check(q["status"] == "expired" and p["status"] == "done", "没结案的那件照旧 3 天过期；结了案的不会被改成过期")

print("\n[9 取消 / 改：只有本人或管理员]")
tb, logs = fresh()
t, _ = add(tb, what="提醒他交作业", due=NOW + 2 * H)
o, _ = add(tb, who=XC, what="小橙的事", due=NOW + 2 * H)
check(Table.can_edit(t, AMU) and not Table.can_edit(t, XC) and Table.can_edit(t, XC, admin=True), "本人能改、别人不能、管理员能")
check([x["n"] for x in tb.mine(AMU, G1)] == [t["n"]] and len(tb.mine(LW, G1, admin=True)) == 2, "抽取时只给他看自己的编号；管理员看这个对话里所有的")
check(tb.mine(AMU, G2) == [], "别的群里看不到这个群的编号")
check(tb.cancel(t, "阿木", NOW) and t["status"] == "cancelled" and not tb.cancel(t, "阿木", NOW), "取消：只取消一次")
check(tb.due_now(NOW + 3 * H) == [o], "取消了的不再去做")
o2, why = tb.edit(o, due=NOW + 5 * H, now=NOW)
check(o2 is o and o["due"] == NOW + 5 * H and o["tries"] == 0, "改时间")
check(tb.edit(o, due=NOW - 3600, now=NOW)[0] is None, "改到已经过了的时间 → 不改")
check(tb.edit(o, what="小橙的新事", now=NOW)[0]["what"] == "小橙的新事", "改内容")
check(tb.edit(t, due=NOW + H, now=NOW)[0] is None, "取消了的不能改")
check(ref_num("#3") == 3 and ref_num("编号 12") == 12 and ref_num("x") is None, "编号的认法")

print("\n[10 别人家的 AI / 清理]")
tb, _ = fresh(keep_days=30)
t, _ = add(tb, who=LW, what="跟它约的", due=NOW + H)
u, _ = add(tb, who=AMU, by=LW, what="它替别人定的", due=NOW + H)
v, _ = add(tb, who=AMU, what="真人的事", due=NOW + 2 * H)
gone = tb.drop_person(LW, "对方是别人家的 AI", NOW)
check({x["n"] for x in gone} == {t["n"], u["n"]} and v["status"] == "pending", "后来被认出是 AI：答应它的、它让定的都划掉，别人的不动")
tb.done(v, "做了", NOW + 2 * H)
tb.prune(NOW + 40 * 86400)
check(tb.find(v["n"]) is None and tb.find(t["n"]) is None, "做完 / 取消的留 30 天就清掉")
w, _ = add(tb, what="欠着道歉的", due=NOW + 41 * 86400, now=NOW + 41 * 86400 - 60)
tb.failed(w, "x", NOW + 42 * 86400, final=True)
tb.prune(NOW + 80 * 86400)
check(tb.find(w["n"]) is not None, "还欠着道歉的不清")

print("\n[11 同一个地方隔 20 秒]")
g = Gap(20)
check(g.ok(G1, 100.0), "第一条：发")
g.mark(G1, 100.0)
check(not g.ok(G1, 110.0) and g.ok(G2, 110.0), "回退检查：同一个群 10 秒后不发（别的群照发）")
check(g.ok(G1, 120.0), "20 秒后发")

print("\n[12 存档：重启不丢]")
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "promise.json"
    s = Store(p)
    tb = Table(s.data["table"], BJ)
    t, _ = add(tb, what="重启以后还在", due=NOW + H)
    s.event("add", "记下 #1", NOW)
    check(s.save(force=True) and p.exists(), "存下来了")
    s2 = Store(p)
    tb2 = Table(s2.data["table"], BJ)
    check([x["what"] for x in tb2.pending()] == ["重启以后还在"] and tb2.d["seq"] == 1, "重新读：表还在、编号接着往下")
    t2, _ = add(tb2, what="第二件", due=NOW + 2 * H)
    check(t2["n"] == 2, "新的编号是 2")
    p.write_text("{坏了", encoding="utf-8")
    warns = []
    s3 = Store(p, warn=warns.append)
    check(s3.data["table"] == {} and warns and list(Path(td).glob("promise.broken-*.json")), "文件坏了：改名留着，从空表开始（不拿空表覆盖）", warns)
    json.loads(json.dumps(s.data))
    check(True, "存档能被 json 原样读写")

print("\n[13 存档：注入 fishkit 的原子写（fsync + 每日 .bak）、坏档用备份恢复、不是对象的也警告、只读、合并写]")


def fk_writer(path, data):
    """main.py 注入的写法（不带插件时区的 clock：备份文件名按北京时间的「今天」）"""
    return fk.atomic_write_json(path, data, indent=1)


def whats(data):
    return [x["what"] for x in (data.get("table") or {}).get("tasks") or []]


def long_digits(texts):
    return [x for x in texts if re.search(r"\d{5,}", str(x))]


TODAY = fk.Clock().now().strftime("%Y%m%d")
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    p = td / "promise.json"
    s = Store(p, writer=fk_writer)
    check(s.loaded_from == "missing" and not s.problem and not s.readonly, "新装：没有存档（loaded_from = missing），不报问题")
    tb = Table(s.data["table"], BJ)
    add(tb, what="第一件", due=NOW + H)
    s.mark()
    check(s.save(force=True) and p.exists() and s.saved_at > 0 and not s.dirty, "注入 fishkit 的写法：写下来了，记了 saved_at（体检看）")
    bak = td / "backups" / f"promise.bak-{TODAY}.json"
    check(not bak.exists(), "第一次写：没有旧文件，不备份")
    add(tb, what="第二件", due=NOW + 2 * H, who=XC)
    s.mark()
    s.save(force=True)
    check(bak.exists() and whats(json.loads(bak.read_text(encoding="utf-8"))) == ["第一件"],
          "当天第二次写之前：旧的那份复制进了 backups/（当天的 .bak）", sorted(x.name for x in td.rglob("*")))
    check(not list(td.glob(".promise.json.*.tmp")) and whats(json.loads(p.read_text(encoding="utf-8"))) == ["第一件", "第二件"],
          "写完：主文件是新的，临时文件都清掉了")
    s2 = Store(p, writer=fk_writer)
    check(s2.loaded_from == "ok" and whats(s2.data) == ["第一件", "第二件"] and s2.health()["loaded_from"] == "ok", "重新读：两件都在（loaded_from = ok）")

    p.write_text("{坏了", encoding="utf-8")
    warns = []
    s3 = Store(p, writer=fk_writer, warn=warns.append)
    check(s3.loaded_from.startswith("backup:") and whats(s3.data) == ["第一件"], "坏档：用最新的那份备份恢复了（当天的 .bak）", s3.loaded_from)
    hl = s3.health()
    check(warns and "备份" in warns[-1] and hl["loaded_from"] == "backup" and hl["backup_day"] == f"{TODAY[4:6]}-{TODAY[6:8]}" and hl["problem"],
          "打了警告；体检看得到「用了哪天的备份」", (warns, hl))
    check(list(td.glob("promise.broken-*.json")) and whats(json.loads(p.read_text(encoding="utf-8"))) == ["第一件"],
          "坏的那份改名 promise.broken-<秒>.json 留着；恢复的马上写回了主文件（下次开机不再找备份）")
    check(not long_digits(warns + [hl["problem"], hl["backup_day"]]), "警告和体检里没有长数字（备份名里的日期、坏档名里的时间戳不原样写）", warns)

    for f in td.glob("promise.broken-*.json"):
        f.unlink()
    p.write_text("[1, 2, 3]", encoding="utf-8")
    warns = []
    s4 = Store(p, writer=fk_writer, warn=warns.append)
    check(warns and "不是对象" in warns[0] and list(td.glob("promise.broken-*.json")),
          "回退检查：是 JSON 但不是对象（是个列表）→ 打警告、改名留着（以前悄悄改名重置，不说一声）", warns)
    check(s4.loaded_from.startswith("backup:") and whats(s4.data) == ["第一件"], "……然后照样用最新的备份恢复")

    shutil.rmtree(td / "backups")
    p.write_text('"一句话"', encoding="utf-8")
    warns = []
    s5 = Store(p, writer=fk_writer, warn=warns.append)
    check(s5.loaded_from == "broken" and s5.data["table"] == {} and warns and "不是对象" in warns[0] and s5.health()["problem"],
          "没有备份：从空表开始（loaded_from = broken），照样警告、体检看得到", (s5.loaded_from, warns))

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    p = td / "promise.json"
    s = Store(p, writer=fk_writer)
    add(Table(s.data["table"], BJ), what="还在")
    s.mark()
    s.save(force=True)
    s.event("add", "记下 #1", NOW)
    s.save(force=True)  # 当天第二次写：上一份进了 backups/
    p.replace(td / f"promise.broken-{int(NOW)}.json")  # 上次读坏了、改了名，用备份恢复以后还没写回主文件就停了
    warns = []
    s6 = Store(p, writer=fk_writer, warn=warns.append)
    check(s6.loaded_from.startswith("backup:") and whats(s6.data) == ["还在"] and warns and p.exists(),
          "主文件不在、坏档还在：接着用备份（不当成新装），并写回主文件", (s6.loaded_from, warns))

    class Locked(Store):
        def _read_text(self):
            raise PermissionError(13, "被别的程序占着")

    before = p.read_text(encoding="utf-8")
    old_tries, stm.READ_TRIES = stm.READ_TRIES, 2
    warns = []
    try:
        s7 = Locked(p, writer=fk_writer, warn=warns.append)
    finally:
        stm.READ_TRIES = old_tries
    s7.event("add", "只读的时候记了一条", NOW)
    check(s7.readonly and s7.loaded_from == "unreadable" and warns and not s7.save(force=True) and p.read_text(encoding="utf-8") == before,
          "读不了（被杀毒 / 同步盘占着）：这次只读、不写盘 —— 不拿空表把好存档盖掉", (s7.loaded_from, warns))

    q = td / "merge.json"
    s8 = Store(q, writer=fk_writer)
    s8.event("add", "a", NOW)
    check(s8.save() and not s8.dirty, "有改动：第一次就写")
    s8.event("add", "b", NOW)
    check(not s8.save() and s8.dirty, "3 秒内又改了：先不写（合并写），还记着脏")
    check(s8.save(force=True) and not s8.dirty and "b" in [e["text"] for e in json.loads(q.read_text(encoding="utf-8"))["events"]], "force：马上写")
    s8.event("add", "c", NOW)
    s8._saved_at -= 10
    ok = asyncio.run(s8.save_async())
    check(ok and not s8.dirty and "c" in [e["text"] for e in json.loads(q.read_text(encoding="utf-8"))["events"]],
          "save_async（后台那一圈用）：写盘放进线程，写下去了")

    def busy_writer(path, data):
        s9.event("add", "写盘的这一下里又来了一条", NOW)  # 在线程里改：写下去的是之前那份拷贝
        return fk.atomic_write_json(path, data, indent=1)

    s9 = Store(td / "busy.json", writer=busy_writer)
    s9.event("add", "x", NOW)
    ok = asyncio.run(s9.save_async(force=True))
    on_disk = [e["text"] for e in json.loads((td / "busy.json").read_text(encoding="utf-8"))["events"]]
    check(ok and s9.dirty and on_disk == ["x"], "写盘的这一下里又改了：还算脏（下一圈再写），写下去的是改之前那份完整的", on_disk)
    s10 = Store(td / "order.json", writer=fk_writer)
    s10._write({"v": "新"}, 5)
    s10._write({"v": "旧"}, 3)
    check(json.loads((td / "order.json").read_text(encoding="utf-8")) == {"v": "新"}, "两路写盘碰上：旧的那份不会盖掉新的（按版本号比）")
    s11 = Store(td / "ev.json")
    s11.event("reject", "这句没认", NOW, cat="quota", uk="u:abcdefghijkl", ck="c:mnopqrstuvwx", masked=True)
    s11.event("add", "记下 #1", NOW)
    e1, e2 = s11.data["events"]
    check(e1["cat"] == "quota" and e1["uk"] == "u:abcdefghijkl" and e1["ck"] == "c:mnopqrstuvwx" and e1["masked"] and not ({"cat", "uk", "ck"} & set(e2)),
          "「最近发生的」可以带 cat / uk / ck（没给就不带这几个键）", (e1, e2))

print("\n[14 暂停 / 恢复（promise-12，面板的写操作）：重复的事停几天]")
tb, logs = fresh(keep_days=30)
dl, _ = add(tb, what="催他睡觉", due=at(2026, 11, 8, 23, 0), repeat="daily")
one, _ = add(tb, what="提醒他关火", due=NOW + H)
check(tb.pause(one, NOW)[0] is None and "只有重复的" in tb.pause(one, NOW)[1] and one["status"] == "pending", "一次性的不能暂停（可以推迟或者取消）")
p, why = tb.pause(dl, NOW, by="面板")
check(p is dl and why == "" and dl["status"] == "paused" and tb.view(dl, NOW)["status_text"] == "暂停了" and dl["paused_at"] == NOW,
      "重复的：暂停了（面板上写「暂停了」）", tb.view(dl, NOW)["status_text"])
check(tb.pause(dl, NOW)[1] == "已经暂停着了", "暂停着的再暂停一次：说已经暂停着了")
check(tb.due_now(at(2026, 11, 9, 23, 30)) == [one] and dl not in tb.pending("task") and dl not in tb.mine(AMU, G1),
      "暂停着的不到点、不算「还没做的」（pending / 给模型看的编号里都没有）")
c = tb.counts(NOW)
snap = tb.snapshot(NOW)
check(c["paused"] == 1 and c["pending"] == 1 and [x["n"] for x in snap["paused"]] == [dl["n"]] and dl["n"] not in [x["n"] for x in snap["past"] + snap["pending"]],
      "counts / snapshot 带上暂停着的（单独一组，不混进「做完的」「还没做的」）", (c, [x["n"] for x in snap["paused"]]))
check(tb.edit(dl, due=NOW + 2 * H, now=NOW) == (None, "这件暂停着：先恢复再改") and tb.snooze(dl, 10, NOW)[1] == "这件暂停着：先恢复再推迟",
      "暂停着的不能改时间、不能推迟（先恢复）")
tb.prune(NOW + 40 * 86400)
check(tb.find(dl["n"]) is dl, "prune 跟还没做的一样留着它（不然 keep_days 以后被清掉）")
r, why = tb.resume(dl, at(2026, 11, 12, 9, 0), by="面板")
check(r is dl and dl["status"] == "pending" and ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-12 23:00" and "paused_at" not in dl,
      "恢复：排好的那次（11-08 23:00）早过了 → 排到下一次（11-12 23:00，中间那几次就算了）", ck.fmt(dl["due"], BJ, "%m-%d %H:%M"))
check(tb.resume(dl, NOW)[1] == "这件没在暂停", "没在暂停的不能恢复")
wk, _ = add(tb, what="周一到周五叫他起床", due=at(2026, 11, 9, 7, 0), repeat="weekly", now=NOW)
tb.pause(wk, NOW)
tb.resume(wk, at(2026, 11, 8, 23, 0))
check(wk["due"] == at(2026, 11, 9, 7, 0), "恢复时还没到排好的那次：照原来的时间")
tb.pause(wk, NOW)
check(tb.cancel(wk, "阿木（指令）", NOW) and wk["status"] == "cancelled", "暂停着的能取消（指令和面板都走 cancel）")
z, _ = add(tb, who=XC, what="小橙的每日提醒", due=NOW + 3 * H, repeat="daily")
tb.pause(z, NOW)
gone = tb.drop_person(XC, "对方是别人家的 AI", NOW)
check(z in gone and z["status"] == "cancelled", "后来被认出是别人家的 AI：暂停着的也一起划掉", gone)

print("\n[15 推迟 / 改时间的边界（promise-12）]")
tb, logs = fresh()
t, _ = add(tb, what="提醒他交作业", due=NOW + H)
check(tb.snooze(t, 0, NOW)[0] is None and tb.snooze(t, 1441, NOW)[0] is None and tb.snooze(t, "乱写", NOW)[0] is None
      and "1～1440" in tb.snooze(t, 0, NOW)[1] and t["due"] == NOW + H, "推迟 0 / 1441 / 乱写的分钟数：不改（1～1440）")
r, why = tb.snooze(t, 10, NOW)
check(r is t and t["due"] == NOW + H + 600 and why == "", "还没到点：从排好的时间往后推 10 分钟")
tb.failed(t, "QQ 没连上", NOW + H + 700, offline=True)
tb.save_draft(t, "写好的那句")
tb.snooze(t, 30, NOW + H + 800)
check(t["due"] == NOW + H + 800 + 1800 and t["tries"] == 0 and not t.get("why") and Table.draft(t) is None,
      "已经过点了（在补）：从现在往后推（写好没发出去的那句作废、重试从头算）", (t["due"] - NOW, t.get("tries"), t.get("draft")))
check(tb.snooze(t, 1440, NOW)[0] is t, "最多推一天（1440 分钟）")
dl, _ = add(tb, what="每天叫他起床", due=at(2026, 11, 9, 8, 0), repeat="daily")
tb.snooze(dl, 15, at(2026, 11, 9, 8, 0))
check(ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-09 08:15" and dl.get("base_due") == at(2026, 11, 9, 8, 0), "重复的推迟 15 分钟：这一次 08:15")
tb.done(dl, "起床啦", at(2026, 11, 9, 8, 15))
check(ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-10 08:00" and "base_due" not in dl,
      "回退检查：推迟只挪这一次 —— 下一次还是 08:00（不然以后天天 08:15）", ck.fmt(dl["due"], BJ, "%m-%d %H:%M"))
tb.snooze(dl, 15, at(2026, 11, 10, 8, 0))
tb.failed(dl, "机器人不在群里", at(2026, 11, 10, 8, 20), final=True)
check(ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-11 08:00", "推迟的这一次没做成：下一次也还是原来的钟点", ck.fmt(dl["due"], BJ, "%m-%d %H:%M"))
tb.snooze(dl, 15, at(2026, 11, 11, 7, 0))
tb.edit(dl, due=at(2026, 11, 11, 9, 0), now=at(2026, 11, 11, 7, 0))
tb.done(dl, "x", at(2026, 11, 11, 9, 0))
check(ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-12 09:00", "推迟以后又改了时间：以后按改的钟点排（推迟记的原来那次作废）")
p, _ = tb.add_promise(G1, G1, "group", AMU, "阿木", "帮他查天气", now=NOW)
check(tb.edit(p, due=NOW + H, now=NOW) == (None, "没说时间的答应不能改时间") and tb.snooze(p, 10, NOW)[1] == "没说时间的答应不能推迟",
      "没说时间的答应：不能改时间、不能推迟")
check(tb.edit(t, due=NOW - 3600, now=NOW)[1] == "新的时间已经过了", "改到已经过了的时间：不改")
tb.cancel(t, "x", NOW)
check(tb.snooze(t, 10, NOW)[0] is None and tb.pause(t, NOW)[0] is None and tb.resume(t, NOW)[0] is None, "取消了的：推迟 / 暂停 / 恢复都不行")

# ───────── 11-27 第 7 批（promise-04 / 10 / 23⑦）─────────
print("\n[16 每隔多久（interval）：排下一次、夜里顺延、一天最多 16 次、最短间隔]")


def hm(ts):
    return ck.fmt(ts, BJ, "%m-%d %H:%M")


def iv(tb, every, due, conv=P_AMU, now=None, **kw):
    return add(tb, what="提醒他喝水", due=due, conv=conv, now=now if now is not None else due - 7200, repeat="interval", every=every, **kw)


tb, logs = fresh()
w, why = iv(tb, 120, at(2026, 11, 9, 16, 0))
check(w and why == "" and w["repeat"] == "interval" and w["every"] == 120 and hm(w["due"]) == "11-09 16:00", "记上了：每 2 小时，第一次 16:00", (w, why))
check(any("记下 #" in x and "每 2 小时" in x for x in logs), "日志写着「每 2 小时」", logs[-1:])
seq = []
for _ in range(4):
    tb.done(w, "喝水啦", w["due"])
    seq.append(hm(w["due"]))
check(seq == ["11-09 18:00", "11-09 20:00", "11-09 22:00", "11-10 08:00"],
      "做完排下一次：18、20、22 点，夜里（23 点 ~ 8 点）那几次顺延到起床 8 点", seq)
tb.done(w, "喝水啦", w["due"])
check(hm(w["due"]) == "11-10 10:00" and w["status"] == "pending", "起床那次以后从 8 点接着隔：10 点", hm(w["due"]))
tb.done(w, "x", at(2026, 11, 13, 9, 7))
check(hm(w["due"]) == "11-13 10:00", "机器人关了几天：一步排到下一个还没到的（10 点那一格），中间那些就算了", hm(w["due"]))
v_ = tb.view(w, NOW)
check(v_["repeat_text"] == "每 2 小时" and v_["every"] == 120 and v_["left_text"] == "", "面板：「每 2 小时」", v_["repeat_text"])
tbn, _ = fresh(interval_night_skip=False)
wn, _ = iv(tbn, 120, at(2026, 11, 9, 22, 0))
tbn.done(wn, "x", wn["due"])
check(hm(wn["due"]) == "11-10 00:00", "夜里顺延关了：半夜照发（00:00）", hm(wn["due"]))
tb, _ = fresh()
wf, _ = iv(tb, 60, at(2026, 11, 8, 23, 30), now=at(2026, 11, 8, 22, 30))
check(hm(wf["due"]) == "11-09 08:00", "第一次就落在夜里（22:30 说「每小时」→ 23:30）：顺延到起床 8 点", hm(wf["due"]))
tbw, _ = fresh(night_from=1, wake_hour=6)
ww, _ = iv(tbw, 120, at(2026, 11, 9, 0, 0), now=at(2026, 11, 8, 22, 0))
tbw.done(ww, "x", ww["due"])
check(hm(ww["due"]) == "11-09 06:00", "夜里跟约束那组一个口径（这里配成 1 点 ~ 6 点）：2 点那次顺延到 6 点", hm(ww["due"]))
tb, _ = fresh()
c16, _ = iv(tb, 30, at(2026, 11, 9, 8, 0), now=at(2026, 11, 9, 7, 0))
for _ in range(15):
    tb.done(c16, "x", c16["due"])
check(hm(c16["due"]) == "11-09 15:30" and tb._day_used(c16, c16["due"]) == 15, "每 30 分钟：8 点起做了 15 次，第 16 次 15:30", hm(c16["due"]))
tb.done(c16, "x", c16["due"])
check(hm(c16["due"]) == "11-10 08:00", "回退检查：一天发够 16 次 → 排到第二天的第一次（夜里那段顺延到 8 点），不再接着每半小时刷", hm(c16["due"]))
tb, _ = fresh()
check(iv(tb, 30, NOW + H, conv=G1)[1].startswith("间隔太短") and "群里最少每 60 分钟" in iv(tb, 45, NOW + H, conv=G1)[1],
      "群里不到 60 分钟的不记（原因写着群里最少 60 分钟）", iv(tb, 45, NOW + H, conv=G1))
check(iv(tb, 60, NOW + H, conv=G1)[0] is not None, "群里每 60 分钟：照记")
check(iv(tb, 20, NOW + 2 * H)[0] is None and "最少每 30 分钟" in iv(tb, 20, NOW + 2 * H)[1], "私聊里每 20 分钟：比最短间隔（默认 30）短 → 不记")
tb15, _ = fresh(min_interval_min=15)
check(iv(tb15, 20, NOW + H)[0] is not None and iv(tb15, 10, NOW + 2 * H)[0] is None, "最短间隔配成 15：20 分钟照记，10 分钟不记")
tb5, _ = fresh(min_interval_min=5)
check(tb5.every_floor() == 15 and tb5.every_floor(group=True) == 60, "配成 5 也夹到 15；群里照旧 60")
check(add(tb, what="x", due=NOW + H, repeat="interval")[1] == "每隔多久没看懂", "每隔多久的、没给间隔 → 不记")
tb, _ = fresh()
D9, D10 = at(2026, 11, 9, 9, 0), at(2026, 11, 9, 10, 0)
d1, _ = iv(tb, 120, D10, now=D9)
d2, why2 = iv(tb, 120, D10 + 120, now=D9 + 60)
d3, why3 = iv(tb, 180, D10 + 120, now=D9 + 60)
check(d2 is d1 and why2 == "dup" and d3 is not d1 and why3 == "", "同一件说两遍 → 还是那一件；间隔不一样 → 各算各的")
check(tb.mine(AMU, P_AMU)[0]["every"] == 120 and tb.due_now(D10 + 1) == [d1], "到点照常进 due_now")
tb.pause(d1, D9 + H)
tb.resume(d1, D10 + 5 * H + 60)
check(d1["status"] == "pending" and hm(d1["due"]) == "11-09 16:00", "暂停到排好的过了再恢复：排到下一格（10 点 + 3 × 2 小时）", hm(d1["due"]))
tb.snooze(d1, 15, d1["due"])
tb.done(d1, "x", d1["due"])
check(hm(d1["due"]) == "11-09 18:00", "推迟只挪这一次：下一次还按原来的格子（16 点 + 2 小时）", hm(d1["due"]))

print("\n[17 一共几次（left）/ 到哪天为止（until）：用完 / 过了就做完]")
tb, logs = fresh()
dl, _ = add(tb, what="提醒他吃药", due=at(2026, 11, 9, 21, 0), repeat="daily", left=3)
check(dl["left"] == 3 and tb.view(dl, NOW)["left_text"] == "还剩 3 次", "每天、一共 3 次（面板「还剩 3 次」）", dl)
tb.done(dl, "吃药啦", dl["due"])
check(dl["left"] == 2 and dl["status"] == "pending" and hm(dl["due"]) == "11-10 21:00", "做了一次：还剩 2 次，排到明天", dl)
r = tb.failed(dl, "他不是机器人的 QQ 好友（私聊发不过去）", dl["due"], final=True)
check(r == "missed" and dl["left"] == 1 and dl["status"] == "pending" and dl["apology"] == "owed", "没做成的这一次也算一次（还剩 1 次）、欠一个道歉", dl)
tb.done(dl, "吃药啦", dl["due"])
check(dl["status"] == "done" and dl["left"] == 0 and dl.get("end_why") == "次数到了" and tb.due_now(at(2026, 11, 20, 21, 0)) == []
      and any("这串做完了（次数到了）" in x for x in logs),
      "回退检查：最后一次做完 → 这串做完了（「连续 7 天」以前会被记成永远每天）", (dl.get("status"), dl.get("end_why")))
tb, _ = fresh()
du, _ = add(tb, what="提醒他吃药", due=at(2026, 11, 9, 8, 0), repeat="daily", until=at(2026, 11, 11, 0, 0))
tb.done(du, "x", du["due"])
check(du["status"] == "pending" and hm(du["due"]) == "11-10 08:00" and tb.view(du, NOW)["left_text"] == "到 11-10 为止", "到 10 号为止：10 号那次还在（面板「到 11-10 为止」）")
tb.done(du, "x", du["due"])
check(du["status"] == "done" and du.get("end_why") == "到了截止的那天", "下一次（11 号）过了截止 → 这串做完了", (du.get("status"), du.get("end_why")))
tb, _ = fresh()
wu, _ = iv(tb, 120, at(2026, 11, 9, 20, 0), until=at(2026, 11, 9, 23, 0))
tb.done(wu, "x", wu["due"])
tb.done(wu, "x", wu["due"])
check(wu["status"] == "done" and len(wu["hist"]) == 2, "每 2 小时、到 23 点为止：20 点、22 点两次就做完了", (wu["status"], len(wu["hist"])))
check(add(tb, what="x", due=at(2026, 11, 12, 8, 0), repeat="daily", until=at(2026, 11, 11, 0, 0))[1].startswith("截止的那天已经过了"),
      "截止比第一次还早 → 不记")
tb, _ = fresh()
pu, _ = add(tb, what="提醒他吃药", due=at(2026, 11, 9, 8, 0), repeat="daily", until=at(2026, 11, 11, 0, 0))
tb.pause(pu, NOW)
r, why = tb.resume(pu, at(2026, 11, 12, 9, 0))
check(r is None and "过了截止" in why and pu["status"] == "done" and "paused_at" not in pu, "暂停着过了截止再恢复：这串记成做完了（不再恢复）", (why, pu["status"]))
tb, _ = fresh()
o1, _ = add(tb, what="提醒他关火", due=NOW + H, left=3, until=NOW + 9 * H)
check("left" not in o1 and "until" not in o1, "一次性的给了次数 / 截止：不记（没意义）")
k1, _ = add(tb, what="每天提醒他吃药", due=at(2026, 11, 9, 21, 0), repeat="daily")
k2, why = add(tb, what="每天提醒他吃药", due=at(2026, 11, 9, 21, 0), repeat="daily", left=7)
check(k2 is k1 and why == "dup" and k1["left"] == 7, "同一件复述时补上了「连续 7 天」：补上（只会少发）")
wk, _ = add(tb, what="工作日叫他起床", due=at(2026, 11, 13, 7, 0), repeat="weekdays", left=2, now=at(2026, 11, 12, 22, 0))
tb.done(wk, "x", wk["due"])
check(hm(wk["due"]) == "11-16 07:00" and wk["left"] == 1, "工作日、一共 2 次：周五做了 → 下周一（还剩 1 次）", hm(wk["due"]))
tb.done(wk, "x", wk["due"])
check(wk["status"] == "done", "周一做完：这串做完了")

print("\n[18 欠着的道歉 30 天转过期（promise-23⑦）]")
tb, logs = fresh(keep_days=30)
ap, _ = add(tb, what="提醒他关火", due=NOW + 60)
tb.failed(ap, "QQ 没连上", NOW + 120, final=True)
check(ap["apology"] == "owed" and ap.get("apo_at") == NOW + 120 and tb.state_for(AMU, G1, NOW + H)["apology"] == [ap], "没做成：欠着道歉（记着从几点欠起）")
tb.prune(NOW + 29 * 86400)
check(ap["apology"] == "owed" and tb.state_for(AMU, G1, NOW + 29 * 86400)["apology"] == [ap], "29 天：还欠着（照常提）")
tb.prune(NOW + 31 * 86400)
check(ap["apology"] == "expired" and ap.get("apo_end") == NOW + 31 * 86400 and tb.state_for(AMU, G1, NOW + 31 * 86400)["apology"] == []
      and tb.counts(NOW + 31 * 86400)["apology"] == 0 and tb.find(ap["n"]) is ap and any("不再提" in x for x in logs),
      "回退检查：30 天他都没来 → 道歉过期：不再进给模型的状态、不算「欠着道歉」；转过期那一刻起再留 30 天（以前永远留着、永远提）", ap)
check(tb.view(ap, NOW)["apology_text"].startswith("道歉过期了"), "面板：「道歉过期了」", tb.view(ap, NOW)["apology_text"])
tb.prune(NOW + 60 * 86400)
check(tb.find(ap["n"]) is ap, "过期以后 29 天：还在（面板看得到）")
tb.prune(NOW + 62 * 86400)
check(tb.find(ap["n"]) is None, "过期以后过了 30 天：清掉")
tb, _ = fresh()
ol, _ = add(tb, what="老存档里欠着的", due=NOW + 60)
tb.failed(ol, "x", NOW + 120, final=True)
ol.pop("apo_at")
tb.prune(NOW + 32 * 86400)
check(ol["apology"] == "expired", "老存档（没有 apo_at）：按最近一次没做成的时刻算 → 一样过期", ol)
tb, _ = fresh()
told, _ = add(tb, what="说过了的", due=NOW + 60)
tb.failed(told, "x", NOW + 120, final=True)
tb.consume(AMU, {"apo": [told["n"]]}, NOW + 200)
tb.prune(NOW + 40 * 86400)
check(told["apology"] == "told" and tb.find(told["n"]) is None, "已经说过的道歉：不改成过期，照常 30 天清掉")
tb, _ = fresh()
rp, _ = add(tb, what="每天提醒他吃药", due=NOW + 60, repeat="daily")
tb.failed(rp, "x", NOW + 120, final=True)
tb.prune(NOW + 31 * 86400)
check(rp["apology"] == "expired" and rp["status"] == "pending", "重复的那件道歉也过期，这串照常（还是等着）")

print("\n[19 被提醒的人不在这个群了：重复的停掉（promise-10，table.stop）]")
tb, logs = fresh(keep_days=30)
sd, _ = add(tb, what="每天提醒他打卡", due=NOW + H, repeat="daily")
one, _ = add(tb, what="提醒他关火", due=NOW + 2 * H)
check(not tb.stop(one, "他不在这个群了", NOW) and one["status"] == "pending", "一次性的不归 stop 管（runner 那边记成没做成）")
check(tb.stop(sd, "他不在这个群了", NOW) and sd["status"] == "paused" and sd["paused_by"] == "插件" and sd["pause_why"] == "他不在这个群了"
      and tb.due_now(NOW + 5 * H) == [one] and any("停了（他不在这个群了）" in x for x in logs), "重复的：停掉（暂停、写着原因），不再到点", sd)
v_ = tb.view(sd, NOW)
check(v_["status_text"] == "暂停了" and v_["pause_why"] == "他不在这个群了" and v_["paused_by"] == "插件", "面板看得到：暂停了、谁停的（插件）、为什么", v_)
check(not tb.stop(sd, "x", NOW), "已经停了的不再停")
tb.prune(NOW + 29 * 86400)
check(sd["status"] == "paused", "停了 29 天：还暂停着（能恢复）")
tb.prune(NOW + 31 * 86400)
check(sd["status"] == "cancelled" and sd.get("cancel_by") == "插件", "停了 30 天还没人恢复：当取消（之后照常清理，不永远留着）", sd["status"])
tb.prune(NOW + 62 * 86400)
check(tb.find(sd["n"]) is None, "再过 30 天：清掉")
tb, _ = fresh()
s2, _ = add(tb, what="每天提醒他打卡", due=NOW + H, repeat="daily")
tb.stop(s2, "他不在这个群了", NOW)
tb.resume(s2, NOW + 600)
check(s2["status"] == "pending" and "pause_why" not in s2 and "paused_by" not in s2, "管理员在面板里恢复：原因清掉，照常到点")
tb.pause(s2, NOW + 700, by="面板")
tb.prune(NOW + 40 * 86400)
check(s2["status"] == "paused", "管理员自己暂停的（不是插件停的）：照旧一直留着")

print("\n[20 （v0.3.0，统一做法十一.4「这一阵」）暂停到某个点（到点自己恢复）、推迟的撤销]")
tb, logs = fresh()
dl, _ = add(tb, what="提醒他背单词", due=at(2026, 11, 9, 8, 0), repeat="daily")
check(tb.pause(dl, NOW, until=NOW - 1)[0] is None and "已经过了" in tb.pause(dl, NOW, until=NOW - 1)[1] and dl["status"] == "pending",
      "暂停到的点已经过了：不改")
r, why = tb.pause(dl, NOW, by="面板", until=at(2026, 11, 11, 21, 30))
check(r is dl and dl["status"] == "paused" and dl["pause_until"] == at(2026, 11, 11, 21, 30) and [x["n"] for x in tb.paused_until()] == [dl["n"]]
      and tb.view(dl, NOW)["pause_until"] == dl["pause_until"],
      "暂停 3 天：状态暂停着、记着到几点（paused_until 列出来，面板「这一阵」用）")
check(not tb.wake_paused(at(2026, 11, 11, 21, 0)) and dl["status"] == "paused", "还没到点：不动")
got = tb.wake_paused(at(2026, 11, 11, 21, 31))
check(got and got[0][0] is dl and got[0][1] and dl["status"] == "pending" and "pause_until" not in dl
      and ck.fmt(dl["due"], BJ, "%m-%d %H:%M") == "11-12 08:00",
      "到点自己恢复：接着排下一次（中间 9 号、10 号、11 号 8 点那几次不补）", (got, ck.fmt(dl["due"], BJ, "%m-%d %H:%M")))
tb.pause(dl, NOW, by="面板")
check("pause_until" not in dl and not tb.paused_until(), "不带点的暂停 = 一直暂停（不在「这一阵」里，手动恢复）")
r, why = tb.pause(dl, NOW + 60, by="面板", until=NOW + 86400)
check(r is dl and dl["pause_until"] == NOW + 86400, "已经暂停着的再给个点：改成暂停到那个点")
tb.resume(dl, NOW + 120, by="面板")
check("pause_until" not in dl and dl["status"] == "pending", "手动恢复：到几点那一条一起清掉")
sd, _ = add(tb, who=XC, what="提醒她喝水", due=NOW + H, repeat="daily")
tb.stop(sd, "她不在这个群了", NOW)
check(tb.pause(sd, NOW, until=NOW + 86400)[0] is None and "插件自己停的" in tb.pause(sd, NOW, until=NOW + 86400)[1],
      "插件自己停掉的（她不在群了）：不能改成到点自己恢复（要接着提醒就手动恢复）")
pu, _ = add(tb, who=LW, what="提醒他吃药", due=at(2026, 11, 9, 9, 0), repeat="daily", until=at(2026, 11, 10, 9, 0))
tb.pause(pu, NOW, until=at(2026, 11, 12, 9, 0))
got = tb.wake_paused(at(2026, 11, 12, 9, 1))
check(got and not got[0][1] and "过了截止" in got[0][2] and pu["status"] == "done", "暂停着过了截止、到点：这串记成做完了（恢复不成，原因写着）", got)
one, _ = add(tb, what="提醒他收衣服", due=NOW + H)
due0 = one["due"]
tb.snooze(one, 60, NOW)
check(one["snooze_from"] == due0 and one["due"] == due0 + 3600, "推迟：记着推迟前的那个点（撤销用）")
r, why = tb.unsnooze(one, NOW + 10, by="面板")
check(r is one and one["due"] == due0 and "snooze_from" not in one, "撤销推迟：改回原来的点")
check(tb.unsnooze(one, NOW + 20)[0] is None, "没在推迟（撤过了）：不认")
tb.snooze(one, 60, NOW)
tb.edit(one, due=NOW + 5 * H, now=NOW)
check(tb.unsnooze(one, NOW + 30)[0] is None and "snooze_from" not in one, "推迟以后又改了时间：撤销推迟不再认（不把改的盖掉）")
rp, _ = add(tb, who=LW, what="提醒他拉伸", due=NOW + H, repeat="daily")
tb.snooze(rp, 10, NOW)
tb.done(rp, "拉伸啦", NOW + H + 700)
check("snooze_from" not in rp and tb.unsnooze(rp, NOW + H + 800)[0] is None, "推迟的那次做过了：撤销不再认（不会把下一次挪回过去的点）")

ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
