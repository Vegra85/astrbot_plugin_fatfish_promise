#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抽取单测（不用装 AstrBot）：python tests/test_extract.py [插件目录 默认上一层]
测 core/extract.py：规则先筛（筛中才花钱）、模型回的 JSON 怎么读、逐项核对 ——
抄的原话得真在机器人那句里、时间得是原话说了的（模型编的不算）、缺字段 / 乱写时间 / 编号不是他的 → 不进表。"""

import json
import sys
from datetime import datetime
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
from core import clock as ck  # noqa: E402
from core import extract as ex  # noqa: E402

RES = []
BJ = ck.BEIJING


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:600]}"))


NOW = datetime(2026, 11, 8, 21, 30, tzinfo=BJ).timestamp()


def show(ts):
    return ck.fmt(ts, BJ, "%Y-%m-%d %H:%M") if ts else None


def v(items, bot, user="", mine=()):
    return ex.validate(items, bot, user, NOW, BJ, mine)


print("[1 规则先筛：筛中才调模型]")
hits = [
    ("好 明天早上 8 点提醒你", "明天早上8点提醒我交作业"),
    ("行，10 分钟后叫你", ""),
    ("等会帮你查一下", "明天会下雨吗"),
    ("回头告诉你", "那首歌叫啥"),
    ("我去睡了 晚安", "晚安"),
    ("我先潜水了", ""),
    ("不说了不说了", ""),
    ("哼 不理你了", ""),
    ("好吧 我不发表情包了", ""),
    ("我少说两句", ""),
    ("先去吃饭了", ""),
    ("记下了", "每天晚上11点叫我睡觉"),
    ("好 8点", "8点叫我起床"),
]
for bot, user in hits:
    hit, why = ex.prefilter(bot, user)
    check(hit, f"筛中：「{bot}」（{why}）")
misses = [
    ("哈哈哈哈 你太逗了", "我今天摔了一跤"),
    ("明天见呀", "我先走啦"),
    ("今天天气不错", "今天热吗"),
    ("8点的电影好看吗", "我8点去看电影"),
    ("晚安~", "晚安"),
    ("我觉得可以", "这个方案行吗"),
    ("", "提醒我"),
]
for bot, user in misses:
    check(not ex.prefilter(bot, user)[0], f"不筛：「{bot}」（他：「{user}」）")
chatter = [
    ("我告诉你一个秘密", "什么秘密"),
    ("记住了，下次注意", "你又说错了"),
    ("到时候再说吧", "周末出去玩吗"),
    ("我帮你看看这段代码", "这段代码报错了"),
    ("给你看个好东西", ""),
    ("你快去睡吧 都这么晚了", "我还不困"),
    ("你睡了吗", ""),
    ("你先睡吧 我还要再玩会", ""),
    ("你去忙吧", "我先去开会"),
    ("你少说两句", ""),
    ("别不理我嘛", ""),
    ("我记得你说过这个", ""),
    ("我们下次再聊", ""),
    ("你吃饭了吗", ""),
    ("他刚才溜了", ""),
    ("好的好的", "我觉得这个不错"),
]
for bot, user in chatter:
    check(not ex.prefilter(bot, user)[0], f"回退检查：日常闲聊不调模型：「{bot}」", ex.prefilter(bot, user))
for bot, user in (("我去睡觉了", ""), ("我也去洗澡了", ""), ("我先走了 拜拜", ""), ("到时候告诉你", "结果出来了吗"), ("明天我帮你问问", "")):
    check(ex.prefilter(bot, user)[0], f"该筛的照样筛：「{bot}」")
check(ex.prefilter("好的", "不用提醒我了", has_mine=True)[0], "他有挂着的事、说「不用提醒了」→ 筛（要认取消）")
check(not ex.prefilter("好的 那就不提醒了", "不用提醒我了", has_mine=False)[0], "回退检查：机器人说「那就不提醒了」、他又没挂着事 → 不筛（「不提醒」不是答应）")
check(ex.prefilter("不提醒你了 明天 8 点直接叫你", "", has_mine=False)[0], "「不提醒你了」后面又答应了「叫你」→ 照样筛")
check(not ex.prefilter("好的", "不用提醒我了", has_mine=False)[0], "他没挂着的事：「不用了」不筛（没东西可取消）")
check(ex.prefilter("好 改到九点", "改到九点吧", has_mine=True)[0], "改时间 → 筛")
check(not ex.prefilter("我去睡了", "", holds=False)[0], "约束关着：「我去睡了」不筛（省一次调用）")
check(not ex.prefilter("好 明天 8 点提醒你", "", tasks=False)[0] and ex.prefilter("我去睡了", "", tasks=False)[0], "到点的事关着：只筛约束")

print("\n[2 模型回的 JSON 怎么读]")
check(ex.parse('{"items": [{"type": "task"}]}') == [{"type": "task"}], "标准的")
check(ex.parse('<think>想一想 {"a":1}</think>\n```json\n{"items": []}\n```') == [], "带思考、带代码块")
check(ex.parse('[{"type": "promise"}]') == [{"type": "promise"}], "直接给了列表")
check(ex.parse("好的，这句没有承诺") is None and ex.parse('{"items": 3}') is None and ex.parse("{坏了") is None, "看不懂 → None（这句不记）")

print("\n[3 到点的事：核对]")
bot, user = "好 明天早上 8 点提醒你交作业", "明天早上8点提醒我交作业"
ok_item = {"type": "task", "what": "提醒他交作业", "when": "明天早上8点", "repeat": "", "via": "", "quote": "明天早上 8 点提醒你交作业"}
acts, rej = v([ok_item], bot, user)
check(len(acts) == 1 and acts[0]["op"] == "task" and show(acts[0]["due"]) == "2026-11-09 08:00" and not rej, "对的：明天 08:00 提醒他交作业", (acts, rej))
check(acts[0]["repeat"] is None and acts[0]["via"] == "", "不重复、没说私聊")
a2, r2 = v([dict(ok_item, quote="我会准时叫你起床的")], bot, user)
check(not a2 and r2 and "找不到" in r2[0][1], "回退检查：它抄的那句机器人根本没说 → 不进表", r2)
a3, _ = v([dict(ok_item, quote="明天早上8点提醒你交作业啦")], bot, user)
check(len(a3) == 1, "抄得不太准（多了个字、少了空格）也认")
a4, r4 = v([dict(ok_item, what="")], bot, user)
check(not a4 and r4, "缺 what → 不进表")
a5, r5 = v([dict(ok_item, when="明天早上8点", quote="到时候提醒你")], "好 到时候提醒你", "到时候提醒我")
check(a5 and a5[0]["op"] == "promise", "回退检查：原话里没说时间、模型写了个时间 → 不当成到点的事（当成没说时间的答应）", (a5, r5))
a6, r6 = v([dict(ok_item, when="下下下个月某天", quote="几分钟后提醒你")], "好 几分钟后提醒你交作业", "过会儿提醒我")
check(not a6 and r6 and r6[0][2] is True and "时间没看懂" in r6[0][1], "原话有时间但模型写的看不懂、原话也算不出 → 不进表，下一轮告诉它没记上", r6)
a7, _ = v([dict(ok_item, when="")], bot, user)
check(a7 and show(a7[0]["due"]) == "2026-11-09 08:00", "模型没写 when：从原话里算")
a8, r8 = v([dict(ok_item, when="今天早上8点")], "好 今天早上8点提醒你", "今天早上8点提醒我")
check(not a8 and r8, "时间已经过了 → 不进表")
a9, _ = v([dict(ok_item, repeat="每天")], bot, user)
check(a9 and a9[0]["repeat"] is None, "回退检查：原话里没说「每天」、模型写了每天 → 只做一次（不然天天发）")
a10, _ = v([dict(ok_item, when="每天晚上11点", repeat="每天", what="催他睡觉", quote="每天晚上11点催你睡觉")],
           "好 以后每天晚上11点催你睡觉", "以后每天晚上11点催我睡觉")
check(a10 and a10[0]["repeat"] == "daily" and show(a10[0]["due"]) == "2026-11-08 23:00", "原话说了每天 → 每天的", a10)
a11, _ = v([dict(ok_item, via="私聊")], bot, user)
check(a11 and a11[0]["via"] == "", "没人说私聊、模型写了私聊 → 照常在群里")
a12, _ = v([dict(ok_item, via="私聊")], "好 明天早上 8 点私聊提醒你交作业", "明天早上8点私聊提醒我交作业")
check(a12 and a12[0]["via"] == "private", "他说了私聊 → 私聊发")
a13, _ = v([dict(ok_item, when="10分钟后", quote="10 分钟后叫你")], "行 10 分钟后叫你", "10分钟后叫我")
check(a13 and abs(a13[0]["due"] - NOW - 600) < 1, "10 分钟后")
a14, _ = v([dict(ok_item, when="每月15号", repeat="每月", quote="每月15号提醒你")], "好 每月15号提醒你交房租", "每月15号提醒我交房租")
check(a14 and a14[0]["repeat"] == "monthly" and a14[0]["dom"] == 15, "每月 15 号：记着几号")
a15, _ = v([dict(ok_item, type="提醒")], bot, user)
check(len(a15) == 1, "type 写成中文「提醒」也认")

print("\n[4 没说时间的答应]")
a, r = v([{"type": "promise", "what": "帮他查明天的天气", "quote": "等会帮你查"}], "等会帮你查一下", "明天会下雨吗")
check(a and a[0]["op"] == "promise" and a[0]["what"] == "帮他查明天的天气", "等会帮你查 → 没说时间的答应")
a, r = v([{"type": "promise", "what": "", "quote": "等会帮你查"}], "等会帮你查一下", "")
check(not a and r, "缺 what → 不记")

print("\n[5 取消 / 改：只认他自己挂着的编号]")
a, r = v([{"type": "cancel", "id": 3, "quote": "好"}], "好 那就不提醒了", "不用提醒了", mine=[3, 5])
check(a == [{"op": "cancel", "n": 3, "quote": "好"}], "取消 #3（他挂着的）")
a, r = v([{"type": "cancel", "id": 9, "quote": "好"}], "好 那就不提醒了", "不用提醒了", mine=[3])
check(not a and r and "不是他挂着的" in r[0][1], "回退检查：#9 不是他的 → 不取消")
a, r = v([{"type": "cancel", "id": "#3"}], "好", "不用了", mine=[3])
check(a and a[0]["n"] == 3, "编号写成「#3」也认")
a, r = v([{"type": "edit", "id": 3, "when": "九点", "quote": "改到九点"}], "好 改到九点", "改到九点吧", mine=[3])
check(a and a[0]["op"] == "edit" and show(a[0]["due"]) == "2026-11-09 09:00", "改到九点（晚上 9 点半说的九点 → 明早 9 点）", a)
a, r = v([{"type": "edit", "id": 3, "when": "", "shift_min": 10, "quote": "推迟10分钟"}], "好 推迟10分钟", "推迟10分钟", mine=[3])
check(a and a[0]["shift"] == 10 and a[0]["due"] is None, "推迟 10 分钟（在原来的时间上加，由表去算）")
a, r = v([{"type": "edit", "id": 3, "when": "", "shift_min": 60, "quote": "好"}], "好 晚点", "晚点再叫我", mine=[3])
check(not a and r, "推迟多久原话里没说、也没别的改动 → 不改")
a, r = v([{"type": "edit", "id": 3, "when": "明天", "quote": "好"}], "好的", "那就推一推吧", mine=[3])
check(not a and r and "原话里没说" in r[0][1], "新时间原话里没说 → 不改")

print("\n[6 约束]")
a, r = v([{"type": "hold", "kind": "sleep", "minutes": None, "quote": "我去睡了"}], "我去睡了 晚安", "晚安")
check(a == [{"op": "hold", "kind": "sleep", "minutes": None, "quote": "我去睡了"}], "我去睡了 → 睡觉（没说多久）")
a, r = v([{"type": "hold", "kind": "lurk", "minutes": 30, "quote": "潜水半小时"}], "我先潜水半小时", "")
check(a and a[0]["minutes"] == 30, "说了半小时 → 30 分钟")
a, r = v([{"type": "hold", "kind": "lurk", "minutes": 120, "quote": "我先潜了"}], "我先潜了", "")
check(a and a[0]["minutes"] is None, "它没说多久、模型自己写了 120 → 按默认")
a, r = v([{"type": "hold", "kind": "sleep", "minutes": None, "quote": "我才不睡"}], "我才不睡 还早呢", "")
check(not a and r, "回退检查：「我才不睡」不算去睡")
a, r = v([{"type": "hold", "kind": "nosticker", "minutes": None, "quote": "这次不发表情包了"}], "这次不发表情包了", "")
check(not a and r, "只说这一次 → 不算一阵子不发")
a, r = v([{"type": "hold", "kind": "nosticker", "minutes": None, "quote": "不发了"}], "好好好 不发了", "别发了")
check(not a and r, "没提表情包 → 不算")
a, r = v([{"type": "hold", "kind": "nosticker", "minutes": None, "quote": "不发表情包了"}], "好吧 不发表情包了", "")
check(a and a[0]["kind"] == "nosticker", "不发表情包了 → 记")
a, r = v([{"type": "hold", "kind": "睡觉", "minutes": None, "quote": "我去睡了"}], "我去睡了", "")
check(a and a[0]["kind"] == "sleep", "kind 写成中文也认")
a, r = v([{"type": "hold", "kind": "fly", "minutes": None, "quote": "我去睡了"}], "我去睡了", "")
check(not a and r, "不认识的种类 → 不记")
a, r = v([{"type": "hold", "kind": "sleep", "minutes": None, "quote": "我去睡了"}], "你快去睡吧", "我困了")
check(not a and r, "机器人根本没说自己去睡（是叫对方去睡）→ 抄的原话对不上，不记")

print("\n[7 乱七八糟的回答]")
a, r = v(["睡觉", 3, None, {"type": "explode"}], "我去睡了", "")
check(not a and len(r) == 4, "不是 dict / 不认识的种类：一律不进表", r)
items = [dict(ok_item, quote="明天早上 8 点提醒你交作业")] * 10
a, r = v(items, bot, user)
check(len(a) + len(r) == 6, "一句话最多看 6 项（模型乱写一大串也不会刷爆表）")
check(ex.validate(None, "x", "y", NOW, BJ) == ([], []), "items 是 None：什么都不做")

print("\n[8 给模型的提示]")
p = ex.build_prompt("11-08（周日）21:30（北京时间）", "group", "阿木", "明天8点提醒我", "好 明天8点提醒你", ["#3 明天 08:00 提醒他交作业"])
check("阿木" in p and "明天8点提醒我" in p and "好 明天8点提醒你" in p and "#3 明天 08:00" in p and "群聊" in p, "提示里有：现在几点、谁、他说的、机器人回的、他挂着的编号")
check("没有" in ex.build_prompt("x", "private", "阿木", "a", "b", []) and "私聊" in ex.build_prompt("x", "private", "a", "a", "b", []), "没挂着的写「没有」；私聊写私聊")
check('{"items"' in ex.SYSTEM and "不许自己推算或编" in ex.SYSTEM, "系统提示要求只输出 JSON、时间不许编")
json.dumps(ex.SYSTEM)

# ───────── v0.1.1（11-10）：时间算不出来的不许悄悄记成别的日子 ─────────
print("\n[9 时间说法从头走一遍（现在 11-08 周日 21:30）]")


def flow(user_, bot_, when_):
    it = {"type": "task", "what": "提醒他", "when": when_, "repeat": "", "via": "", "quote": bot_}
    return v([it], bot_, user_)


a, r = flow("下个月第二个周五提醒我交房租", "好，下个月第二个周五提醒你交房租", "下个月第二个周五")
check(not a and r and r[0][2] is True and "时间没看懂" in r[0][1],
      "回退检查：「下个月第二个周五」算不出来 → 不进表、下一轮告诉模型没记上（老的悄悄记成这周五）", (a, r))
a, r = flow("下个月5号提醒我还信用卡", "行，下个月5号提醒你", "下个月5号")
check(a and a[0]["op"] == "task" and show(a[0]["due"]) == "2026-12-05 09:00", "「下个月 5 号」→ 12-05", (a, r))
a, r = flow("下个月20号提醒我还信用卡", "行，下个月20号提醒你", "下个月20号")
check(a and a[0]["op"] == "task" and show(a[0]["due"]) == "2026-12-20 09:00", "回退检查：「下个月 20 号」→ 12-20（老的记成这个月 20 号）", (a, r))
a, r = flow("周五8点叫我", "好 周五8点叫你", "周五8点")
check(a and show(a[0]["due"]) == "2026-11-13 08:00", "回退检查：「周五 8 点」→ 周五 08:00（老的读成 58 点、没记上）", (a, r))
a, r = flow("三天后早上8点叫我", "好的，三天后早上8点叫你", "三天后早上8点")
check(a and show(a[0]["due"]) == "2026-11-11 08:00", "回退检查：「三天后早上 8 点」→ 11-11 08:00（老的记成 21:30）", (a, r))
a, r = flow("周末早上9点叫我起床", "好 周末早上9点叫你", "周末早上9点")
check(a and show(a[0]["due"]) == "2026-11-14 09:00", "回退检查：周日晚上说「周末早上 9 点」→ 下一个周六（老的记成明天）", (a, r))
a, r = flow("月底晚上8点提醒我交房租", "好 月底晚上8点提醒你交房租", "月底晚上8点")
check(a and show(a[0]["due"]) == "2026-11-30 20:00", "回退检查：「月底晚上 8 点」→ 11-30 20:00（老的记成明晚）", (a, r))
a, r = v([{"type": "task", "what": "提醒他交房租", "when": "每个月底晚上8点", "repeat": "每月", "via": "", "quote": "每个月底晚上8点提醒你交房租"}],
         "好 每个月底晚上8点提醒你交房租", "每个月底晚上8点提醒我交房租")
check(a and show(a[0]["due"]) == "2026-11-30 20:00" and a[0]["repeat"] == "monthly" and a[0]["dom"] == 31,
      "回退检查：「每个月底晚上 8 点」→ 11-30 20:00、每月、记着是月底（老的记成今晚、之后每月 8 号）", (a, r))
a, r = flow("明年12月25号提醒我", "好，明年12月25号提醒你", "明年12月25号")
check(not a and r and r[0][2] is True and "太远" in r[0][1], "回退检查：「明年 12 月 25 号」→ 太远了不进表、告诉模型（老的记成今年的）", (a, r))
a, r = flow("下周8点提醒我开会", "好 下周8点提醒你开会", "下周8点")
check(not a and r and r[0][2] is True, "回退检查：「下周 8 点」没说周几 → 不进表、告诉模型（老的记成明早 8 点）", (a, r))
a, r = flow("国庆节早上8点叫我", "好 国庆节早上8点叫你", "国庆节早上8点")
check(not a and r and r[0][2] is True, "回退检查：节日算不出来 → 不进表、告诉模型", (a, r))
a, r = flow("下个月第二个周五提醒我交房租", "好，下个月第二个周五提醒你交房租", "")
check(not a and r and r[0][2] is True, "回退检查：模型没写 when、从原话里算也算不出 → 不进表（不拿原话里的「周五」凑一个）", (a, r))
a, r = v([{"type": "edit", "id": 3, "when": "下个月第二个周五", "shift_min": 0, "what": "", "quote": "改到下个月第二个周五"}],
         "好 改到下个月第二个周五", "改到下个月第二个周五吧", mine=[3])
check(not a and r and r[0][2] is True, "回退检查：改时间改成算不出来的 → 不改、告诉模型（老的悄悄改成这周五）", (a, r))
a, r = v([{"type": "edit", "id": 3, "when": "下个月5号", "shift_min": 0, "what": "", "quote": "改到下个月5号"}],
         "好 改到下个月5号", "改到下个月5号吧", mine=[3])
check(a and show(a[0]["due"]) == "2026-12-05 09:00", "改到「下个月 5 号」→ 12-05", (a, r))

# ───────── promise-06（11-27）：没说时间的答应，它当场说「查到了」就结案 ─────────
print("\n[10 兑现了：先筛（只在他挂着没说时间的答应时才看「查到了 / 结果是」）]")
DONE_LINES = ("查到了，明天是晴天", "找到了 就是这首", "弄好了，发你了", "搞定了", "结果是 3 比 1", "答案是 42")
for b in DONE_LINES:
    hit, why = ex.prefilter(b, "", has_prom=True)
    check(hit and "做完了" in why, f"他挂着没说时间的答应、它说「{b}」→ 筛中（{why}）")
for b in DONE_LINES:
    check(not ex.prefilter(b, "")[0], f"回退检查：他没挂着（老调用不给 has_prom）：「{b}」照旧不筛（平时说「找到了」不花钱）")
check(not ex.prefilter("今天天气不错", "", has_prom=True)[0] and not ex.prefilter("我去帮你看看", "", has_prom=True)[0],
      "挂着也没用：它没说做完了（没有兑现词）→ 不筛")
check(not ex.prefilter("查到了", "", has_prom=True, tasks=False)[0], "到点的事这块关着：不筛")
check("6. " in ex.SYSTEM and '"type": "done"' in ex.SYSTEM and "没说时间" in ex.SYSTEM.split("6. ", 1)[1] and "六种" in ex.SYSTEM,
      "抽取的系统提示多了第 6 种 done（只写定义：编号 + 照抄的原话）", ex.SYSTEM[-400:])
json.dumps(ex.SYSTEM)

print("\n[11 兑现了：核对（编号得是他挂着的没说时间的那件、抄的话得真在机器人那句里）]")
DONE_BOT = "查到了，明天是晴天，最高 15 度"
dn = {"type": "done", "id": 3, "quote": "查到了，明天是晴天"}
a, r = ex.validate([dn], DONE_BOT, "", NOW, BJ, mine=[3, 5], proms=[3])
check(a == [{"op": "done", "n": 3, "quote": "查到了，明天是晴天"}] and not r, "对的：#3 是他挂着的没说时间的答应、原话对得上 → 结案", (a, r))
a, r = ex.validate([dict(dn, id="#3", type="完成")], DONE_BOT, "", NOW, BJ, mine=[3], proms=[3])
check(a and a[0]["op"] == "done" and a[0]["n"] == 3, "编号写成「#3」、type 写成中文「完成」也认", a)
a, r = ex.validate([dict(dn, id=9)], DONE_BOT, "", NOW, BJ, mine=[3, 9], proms=[3])
check(not a and r and "不是他挂着的没说时间的答应" in r[0][1] and r[0][2] is False, "回退检查：#9 不是他挂着的没说时间的那件（是到点的事 / 别人的）→ 不结案", r)
a, r = ex.validate([dict(dn, quote="我已经帮你订好票了")], DONE_BOT, "", NOW, BJ, mine=[3], proms=[3])
check(not a and r and "找不到" in r[0][1], "回退检查：抄的那句机器人没说过 → 不结案", r)
a, r = ex.validate([dn], DONE_BOT, "", NOW, BJ, mine=[3])
check(not a and r, "老调用方（不给 proms）：done 一律不认", r)
a, r = ex.validate([dict(dn, quote="明天是晴天")], "我帮你看了下 明天是晴天", "", NOW, BJ, mine=[3], proms=[3])
check(not a and r and "没说做完了" in r[0][1], "机器人那句里根本没有「查到了 / 结果是」这类话 → 不结案（模型说了不算）", r)
a, r = ex.validate([dict(dn, quote="还没查到")], "还没查到，等我找到了告诉你", "", NOW, BJ, mine=[3], proms=[3])
check(not a and r, "抄的是「还没查到」→ 不结案", r)
a, r = ex.validate([{"type": "done", "quote": "查到了"}], DONE_BOT, "", NOW, BJ, mine=[3], proms=[3])
check(not a and r, "没写编号 → 不结案", r)

print("\n[12 没记上的原因归类（「最近发生的」里的 cat，面板 / 体检按它分类）]")
CATS = [("时间没看懂（下下个月某天）", "when"), ("新的时间没看懂（九点半）", "when"), ("那个时间已经过了", "past"),
        ("新的时间已经过了", "past"), ("时间太远了", "far"), ("它抄的那句在机器人的话里找不到", "quote"),
        ("编号 9 不是他挂着的", "id"), ("编号 9 不是他挂着的没说时间的答应", "id"),
        ("他已经挂着 5 件到点的事（每人最多 5 件）", "full"), ("今天已经答应他 10 件了（每人每天最多 10 件）", "daily"),
        ("不知道是给谁的", "who"), ("格式不对", "check"), ("说的是不走 / 不睡", "check"), ("", "check")]
got = [(w, ex.reject_cat(w)) for w, _ in CATS]
check(got == CATS, "核对没通过 / 表里记不上的每种原因都归到对的类（「不是他挂着的」不会被当成「挂满了」）", [g for g, c in zip(got, CATS) if g != c])
_, rj = v([dict(ok_item, when="下下下个月某天", quote="几分钟后提醒你")], "好 几分钟后提醒你交作业", "过会儿提醒我")
check(rj and ex.reject_cat(rj[0][1]) == "when", "validate 给的原因原样归得了类（时间没看懂 → when）", rj)

print("\n[13 （promise-05）句尾的「我去睡了」：不等抽取马上就算（strong_leave，只认它自己说的、最后一句、很窄的一小类）]")
STRONG_HITS = [
    ("我去睡了 晚安", ("sleep", None)),
    ("先潜了", ("lurk", None)),
    ("下线了", ("away", None)),
    ("我先去吃饭了", ("away", None)),
    ("好 明早8点叫你起床 我先去睡了", ("sleep", None)),
    ("困了我去睡了", ("sleep", None)),
    ("我去睡啦~ 大家晚安", ("sleep", None)),
    ("我去睡了哦，你也早点休息哦", ("sleep", None)),
    ("那我先去吃饭啦 一会儿见", ("away", None)),
    ("溜了溜了", ("away", None)),
    ("我先睡半小时", ("sleep", 30.0)),
    ("我先潜水二十分钟", ("lurk", 20.0)),
    ("我先去吃饭了 半小时后回来", ("away", 30.0)),
    ("我去睡了 🌙", ("sleep", None)),
]
for bot, want in STRONG_HITS:
    got = ex.strong_leave(bot)
    check(got == want, f"算：「{bot}」→ {want}", got)
check(all(ex.prefilter(b)[0] for b, _ in STRONG_HITS), "这些都在规则先筛的词里（后台照样会去抽、抽回来再纠正）",
      [b for b, _ in STRONG_HITS if not ex.prefilter(b)[0]])
STRONG_MISSES = [
    ("你快去睡吧", "说的是对方"),
    ("我才不睡", "说的是不睡"),
    ("他说「我睡了」", "引号里的（转述）"),
    ("要不要我先睡了？", "问句"),
    ("我睡了吗", "问句"),
    ("我还不睡", "说的是不睡"),
    ("他说：「好的，我先睡了」", "引号里的（引号跨了逗号）"),
    ("我去睡了，明天再聊这个话题", "最后一句不是要走（交给抽取）"),
    ("我去睡了，你呢？", "最后一句是在问他"),
    ("要是困了我就先睡了", "假设"),
    ("我刚睡了半小时", "过去的事"),
    ("这个群都睡了", "说的是别人"),
    ("大家都睡了", "说的是别人"),
    ("我不想睡了", "不想睡"),
    ("刚才睡不着 现在先睡了", "整段里有「睡不着」：拿不准，交给抽取"),
    ("我把消息撤了", "撤回消息不是走开"),
    ("哼 不理你了", "不理某人不在这一小类（交给抽取）"),
    ("不说了不说了", "不说了不在这一小类（交给抽取）"),
    ("我先睡了吧", "「吧」：拿不准"),
    ("晚安", "只是道晚安"),
    ("", "空的"),
]
for bot, why in STRONG_MISSES:
    check(ex.strong_leave(bot) is None, f"不算：「{bot}」（{why}）", ex.strong_leave(bot))
check(ex.strong_leave_say("我去睡了 晚安") == ("sleep", None, "我去睡了") and ex.strong_leave_say("好 明早8点叫你起床 我先去睡了")[2] == "我先去睡了",
      "认出来的那一句（记进约束的「它说的」）：只要要走的那一句，不带后面的晚安、前面答应的事", ex.strong_leave_say("我去睡了 晚安"))
check(ex.strong_leave("<think>我可以说我先去睡了</think>还好，不困") is None, "思考里的不算")
_, rj = v([{"type": "hold", "kind": "sleep", "minutes": None, "quote": "我还不睡"}], "我还不睡")
check(rj and rj[0][1] == ex.NOT_LEAVING_WHY, "「说的是不走 / 不睡」的原因是个常量（后台据此撤掉规则先记上的那条）", rj)

# ───────── 11-27 第 7 批（promise-04）：每隔多久 / 一共几次 / 到哪天为止 ─────────
print("\n[14 每隔多久（repeat = interval）：得是原话里说过的；间隔太短的不记、告诉模型]")


def tk(when, quote, repeat="", what="提醒他喝水"):
    return {"type": "task", "what": what, "when": when, "repeat": repeat, "via": "", "quote": quote}


def vs(items, bot, user="", scene=None, min_every=None):
    return ex.validate(items, bot, user, NOW, BJ, scene=scene, min_every=min_every)


a, r = vs([tk("每两小时", "每两小时提醒你喝水")], "好 每两小时提醒你喝水", "每两小时提醒我喝水", scene="private")
check(a and a[0]["repeat"] == "interval" and a[0]["every"] == 120 and show(a[0]["due"]) == "2026-11-08 23:30" and not r,
      "回退检查：「每两小时提醒你喝水」→ 每 2 小时（第一次从现在起两小时后）（复核实测：以前记成「时间没看懂」）", (a, r))
a, r = vs([tk("每两小时", "每两小时提醒你喝水")], "好 每两小时提醒你喝水", "", scene="group")
check(a and a[0]["every"] == 120, "群里每 2 小时：够 60 分钟，照记", (a, r))
a, r = vs([tk("从明天早上9点开始每隔一个半小时", "从明天早上9点开始每隔一个半小时提醒你")], "好 从明天早上9点开始每隔一个半小时提醒你", "")
check(a and a[0]["every"] == 90 and show(a[0]["due"]) == "2026-11-09 09:00", "说了从几点开始：第一次就是那个点", a)
a, r = vs([tk("每两小时", "两小时后提醒你喝水", repeat="每2小时")], "好 两小时后提醒你喝水", "两小时后提醒我喝水")
check(a and a[0]["repeat"] is None and "every" not in a[0] and show(a[0]["due"]) == "2026-11-08 23:30",
      "回退检查：原话只说了「两小时后」、模型写成每两小时 → 只做一次（原话没说「每…」不记成间隔）", a)
a2, r2 = vs([tk("每两小时", "每两小时叫你起来活动")], "好 每两小时提醒你喝水", "", scene="private")
check(not a2 and r2 and "找不到" in r2[0][1], "抄的话对不上照旧不记（间隔也一样先核对抄的那句）", r2)
a, r = vs([tk("每半小时", "每半小时提醒你喝水")], "好 每半小时提醒你喝水", "", scene="group")
check(not a and r and r[0][2] is True and "间隔太短" in r[0][1] and "群里最少每 60 分钟" in r[0][1] and ex.reject_cat(r[0][1]) == "every",
      "群里不到 60 分钟的不记、下一轮告诉模型（tell=True，原因写着群里最少 60 分钟；没记上的种类 every）", r)
a, r = vs([tk("每半小时", "每半小时提醒你喝水")], "好 每半小时提醒你喝水", "", scene="private")
check(a and a[0]["every"] == 30, "私聊里每 30 分钟：够最短间隔（默认 30），照记", (a, r))
a, r = vs([tk("每隔20分钟", "每隔20分钟提醒你喝水")], "好 每隔20分钟提醒你喝水", "", scene="private")
check(not a and r and r[0][2] is True and "最少每 30 分钟" in r[0][1], "私聊里每 20 分钟：比配置的最短间隔（30）短 → 不记、告诉模型", r)
a, r = vs([tk("每隔20分钟", "每隔20分钟提醒你喝水")], "好 每隔20分钟提醒你喝水", "", scene="private", min_every=15)
check(a and a[0]["every"] == 20, "最短间隔配成 15：私聊每 20 分钟照记", (a, r))
a, r = vs([tk("每隔10分钟", "每隔10分钟提醒你喝水")], "好 每隔10分钟提醒你喝水", "", scene="private", min_every=5)
check(not a and r and "最少每 15 分钟" in r[0][1], "配成 5 也夹到 15（再短就是刷屏）", r)
a, r = vs([tk("每隔45分钟", "每隔45分钟提醒你喝水")], "好 每隔45分钟提醒你喝水", "", scene="group", min_every=15)
check(not a and r and "群里最少每 60 分钟" in r[0][1], "配成 15 也不改群里的 60 分钟", r)
a, r = vs([tk("每隔两三个小时", "每隔两三个小时提醒你")], "好 每隔两三个小时提醒你", "")
check(not a and r and r[0][2] is True and "时间没看懂" in r[0][1], "「每隔两三个小时」说不清 → 不记、告诉模型", r)
a, r = vs([tk("每小时", "每小时提醒你喝水")], "好 每小时提醒你喝水", "", scene="group")
check(a and a[0]["every"] == 60 and a[0]["op"] == "task", "「每小时」（没带数）：照记成每 60 分钟（不当成没说时间的答应）", a)

print("\n[15 一共几次 / 连续几天 / 到哪天为止（left / until）：从模型抄的 when / quote 里认、原话里也得有]")
DRUG = "提醒他吃药"
a, r = vs([tk("每天晚上9点，连续7天", "每天晚上9点提醒你吃药，连续7天", "每天", DRUG)], "好的，每天晚上9点提醒你吃药，连续7天", "")
check(a and a[0]["repeat"] == "daily" and a[0]["left"] == 7 and show(a[0]["due"]) == "2026-11-09 21:00" and not r,
      "回退检查：「每天晚上 9 点提醒你吃药，连续 7 天」→ 每天 + 一共 7 次（复核实测：以前记成永远每天）", (a, r))
a, r = vs([tk("连续7天每天晚上9点", "提醒你吃药", "每天", DRUG)], "好的 提醒你吃药", "连续7天每天晚上9点提醒我吃药")
check(a and a[0]["repeat"] == "daily" and a[0]["left"] == 7, "「连续 7 天」在他的话里、模型抄进了 when：照认", a)
a, r = vs([tk("连续7天晚上9点", "提醒你吃药", "", DRUG)], "好的 提醒你吃药", "连续7天晚上9点提醒我吃药")
check(a and a[0]["repeat"] == "daily" and a[0]["left"] == 7, "没说「每天」只说「连续 7 天晚上 9 点」= 每天、7 次", a)
a, r = vs([tk("每天晚上11点", "每天晚上11点叫你睡觉", "每天", "叫他睡觉")], "辛苦了 每天晚上11点叫你睡觉", "我连续7天加班了，每天晚上11点叫我睡觉")
check(a and a[0]["repeat"] == "daily" and "left" not in a[0] and "until" not in a[0],
      "回退检查：他随口说的「我连续 7 天加班了」不是这件的次数（模型没抄进 when / quote）→ 照旧每天", a)
a, r = vs([tk("每天晚上9点，连续7天", "每天晚上9点提醒你吃药", "每天", DRUG)], "好的，每天晚上9点提醒你吃药", "每天晚上9点提醒我吃药")
check(a and a[0]["repeat"] == "daily" and "left" not in a[0], "模型自己编了「连续 7 天」、原话里没有 → 不认（只做每天）", a)
a, r = vs([tk("每两小时，一共3次", "每两小时提醒你喝水")], "好 每两小时提醒你喝水，一共3次", "", scene="private")
check(a and a[0]["repeat"] == "interval" and a[0]["left"] == 3, "每两小时、一共 3 次 → interval + 3 次", a)
a, r = vs([tk("每天早上8点，到15号为止", "每天早上8点提醒你", "每天")], "好 每天早上8点提醒你，到15号为止", "")
check(a and a[0]["repeat"] == "daily" and show(a[0]["due"]) == "2026-11-09 08:00" and show(a[0]["until"]) == "2026-11-16 00:00",
      "回退检查：「每天早上 8 点，到 15 号为止」→ 第一次明早 8 点（不是 15 号）、到 15 号过完为止", a)
a, r = vs([tk("每两小时，连续3天", "每两小时提醒你喝水")], "好 每两小时提醒你喝水，连续3天", "", scene="private")
check(a and a[0]["repeat"] == "interval" and show(a[0]["until"]) == "2026-11-11 00:00" and "left" not in a[0],
      "每两小时、连续 3 天 → 从第一次那天算起 3 天（11-08、09、10）", a)
a, r = vs([tk("每周三晚上8点，连续4周", "每周三晚上8点提醒你", "每周")], "好 每周三晚上8点提醒你，连续4周", "")
check(a and a[0]["repeat"] == "weekly" and a[0]["left"] == 4, "每周三、连续 4 周 → 4 次", a)
a, r = vs([tk("从后天早上8点开始每天，到明天为止", "每天提醒你", "每天")], "好 从后天早上8点开始每天提醒你，到明天为止", "")
check(not a and r and r[0][2] is True and "截止的那天已经过了" in r[0][1] and ex.reject_cat(r[0][1]) == "past",
      "截止比第一次还早 → 不记、告诉模型", r)
a, r = vs([tk("明天早上8点，一共3次", "明天早上8点提醒你")], "好 明天早上8点提醒你，一共3次", "")
check(a and a[0]["repeat"] is None and "left" not in a[0], "一次性的说了「一共 3 次」（说不清每隔多久）→ 照旧只做一次", a)
a, r = vs([tk("截止到15号", "截止到15号那天提醒你交作业", what="提醒他交作业")], "好 截止到15号那天提醒你交作业", "作业截止到15号")
check(a and a[0]["repeat"] is None and show(a[0]["due"]) == "2026-11-15 09:00" and "until" not in a[0],
      "回退检查：一次性的「截止到 15 号」照老样子按 15 号那天算（只给重复的去掉截止那几个字）", (a, r))
a, r = v([ok_item], "好 明天早上 8 点提醒你交作业", "明天早上8点提醒我交作业")
check(a and set(a[0]) == {"op", "what", "due", "repeat", "via", "quote", "when", "dom"}, "老的到点的事：动作里还是那几个字段（没有 every / left / until）",
      (a, r))
check("每隔多久" in ex.SYSTEM and "连续几天 / 一共几次 / 到几号为止" in ex.SYSTEM, "抽取的系统提示：repeat 可以写每隔多久、when 连同次数 / 截止一起抄（只写格式）")

# ───────── 11-27 复查：一次性的「截止到明天晚上 8 点」—— 截止那段就是那一次的日子，不去掉（以前提前一两天）─────────
print("\n[16 一次性的「截止到 / 直到 + 哪天 + 几点」：日子留着（复查 1）]")
REPORT = "提醒他交报告"
ONE_SHOT = [
    ("截止到明天晚上8点", "截止到明天晚上8点提醒你交报告", "2026-11-09 20:00"),
    ("直到后天下午3点", "直到后天下午3点提醒你交报告", "2026-11-10 15:00"),
    ("截止到15号晚上8点提醒你", "截止到15号晚上8点提醒你交报告", "2026-11-15 20:00"),
    ("截至后天中午12点前提醒你", "截至后天中午12点前提醒你交报告", "2026-11-10 12:00"),
]
for when_, bot_, want in ONE_SHOT:
    a, r = vs([tk(when_, bot_, what=REPORT)], "好 " + bot_, "")
    check(a and a[0]["repeat"] is None and show(a[0]["due"]) == want and "until" not in a[0],
          f"回退检查：一次性的「{when_}」→ {want}（复查实测：以前日子被去掉、记成今天那个钟点）", (a, r))
a, r = vs([tk("连续7天晚上9点，到15号为止", "连续7天晚上9点提醒你吃药，到15号为止", what=DRUG)], "好 连续7天晚上9点提醒你吃药，到15号为止", "")
check(a and a[0]["repeat"] == "daily" and a[0]["left"] == 7 and show(a[0]["due"]) == "2026-11-09 21:00",
      "没说每天的「连续 7 天晚上 9 点，到 15 号为止」照旧当重复的：第一次是明晚 9 点（不是 15 号）", (a, r))
check(ex._first_due("截止到明天晚上8点", "", "", NOW, BJ, True) == ex._first_due("晚上8点", "", "", NOW, BJ, True),
      "重复的照旧去掉截止那段再算第一次（截止只当到哪天为止）")

print("\n[17 带将来时间的「明天我要出门了」不是现在就走：交给抽取（复查 4）]")
LATER_MISSES = [
    ("明天我要出门了", "明天的事"), ("下周我就要出门了", "下周的事"), ("十二点我准时下线了", "说了几点才走"),
    ("待会儿就去睡了", "待会"), ("我晚点再睡了", "晚点"), ("还没呢，等会儿再去睡了", "等会"), ("一会儿我也要睡了", "一会儿"),
    ("23:00下线了", "说了几点"), ("周五我就出门了", "周五"), ("我妈去吃饭了", "说的是别人"), ("我室友先睡了", "说的是别人"),
]
for bot, why in LATER_MISSES:
    check(ex.strong_leave(bot) is None, f"不算：「{bot}」（{why}，交给抽取）", ex.strong_leave_say(bot))
check(ex.strong_leave("我先睡半小时") == ("sleep", 30.0) and ex.strong_leave("我去眯一会儿") == ("sleep", None)
      and ex.strong_leave("那我先下线了，明天见") == ("away", None),
      "时长（先睡半小时 / 眯一会儿）和收尾的「明天见」照算：只看要走的那几个字前面", (ex.strong_leave("我去眯一会儿"), ex.strong_leave("那我先下线了，明天见")))

ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
