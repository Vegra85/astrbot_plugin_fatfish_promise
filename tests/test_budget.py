#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""花钱可控（鱼力max 统一做法一.3、promise-07）的单测：core/spend.py + modules/runner.py 里抽取调模型之前那一步。
不装 AstrBot 也能跑：python tests/test_budget.py [插件目录 默认上一层]
用真的 fishkit 账本（CostLedger）和真的存档（core/store.py，临时目录），假的宿主和假的模型：
  - 抽取到每日上限：不调模型，记一条「没记上」事件（cat=quota，带打码的人键 / 对话键）；日志一天一行
  - 同一个对话每小时上限：别的对话照常，过一小时恢复
  - 填 0 = 这一处不调模型（不是「不限」）
  - 失败不扣名额（每日的、每小时的都不扣）；同一处连续失败 5 次停 10 分钟，到点恢复；恢复后第一次又失败马上再停
  - 重新读存档以后：今天的次数、熔断都还在（重启不清零）
  - 按插件的时区换天
  - 抽取模型留空（用的是对话模型）：没改过的每日上限按 100 算
  - 记 token：拿得到 usage 记真的，拿不到按字数估
号码都是编的 5 位以内的数，名字也是编的。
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
TMP = Path(tempfile.mkdtemp(prefix="promise_budget_"))


class _Logger:
    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append("WARN " + str(m))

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
SP = importlib.import_module(f"{d.name}.core.spend")
ST = importlib.import_module(f"{d.name}.core.store")
T = importlib.import_module(f"{d.name}.core.table")
Hd = importlib.import_module(f"{d.name}.core.hold")
ck = importlib.import_module(f"{d.name}.core.clock")
FK = importlib.import_module(f"{d.name}.fishkit")

RES = []
BJ = ck.BEIJING
G1, G2 = "napcat:GroupMessage:7001", "napcat:GroupMessage:7002"
AMU, XC = "10001", "20002"
NAMES = {AMU: "阿木", XC: "小橙"}
NOW = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()
EMPTY = '{"items": []}'


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


def at(y, mo, d_, h, mi):
    return datetime(y, mo, d_, h, mi, tzinfo=BJ).timestamp()


def leaks(text):
    s = str(text)
    return [x for x in ("7001", "7002", AMU, XC) if re.search(rf"(?<!\d){x}(?!\d)", s)] + [x for x in NAMES.values() if x in s]


class Bridge:
    def __init__(self):
        self.calls = []  # (模型, 提示)
        self.reply = EMPTY
        self.fail = False

    def is_ai(self, uid):
        return False

    async def provider_id(self, conf, umo):
        return conf or "chat"

    async def llm(self, pid, system, prompt, timeout=30):
        self.calls.append((pid, prompt))
        if self.fail:
            raise RuntimeError("模型挂了")
        return self.reply(prompt) if callable(self.reply) else self.reply


class Host:
    """假宿主：配置从 conf 读；存档、账本、名额都是真的（main.py 就是这么接的，只是这里不用 fishkit 的写盘）"""

    def __init__(self, conf=None, path=None, tz_name="Asia/Shanghai"):
        self.t = NOW
        self.conf = conf or {}
        self.tz, self.tz_label = BJ, "北京时间"
        self.table = T.Table({}, BJ, {})
        self.holds = Hd.Holds({}, BJ)
        self.bridge = Bridge()
        self.path = Path(path) if path else TMP / f"promise_{len(list(TMP.iterdir()))}.json"
        self.store = ST.Store(self.path)
        self.masker = FK.Masker("test-salt-for-budget")
        self.ledger = FK.CostLedger(self.store, clock=FK.Clock(override=tz_name))
        self.spend = SP.Spend(self.ledger, self.store.data["stats"], mark=self.store.mark, log=LOGS.append, day=self.ledger.day)

    def c(self, group, key, default):
        return self.conf.get(group, {}).get(key, default)

    def now(self):
        return self.t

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
        self.store.save(force)

    def tick_sec(self):
        return 20.0


def said(h, conv=G1, uid=AMU, bot="好 明早8点提醒你交作业"):
    return {"conv": conv, "umo": conv, "scene": "group", "uid": uid, "name": NAMES.get(uid, ""), "admin": False, "ai": False,
            "bot": bot, "user": "明早8点提醒我交作业", "now": h.t, "mine": []}


def run(r, x):
    asyncio.run(r.extract(x))


def rejects(h, cat=None):
    return [e for e in h.store.data["events"] if e.get("kind") == "reject" and (cat is None or e.get("cat") == cat)]


CHEAP = {"provider_id": "cheap"}

print("[1 抽取：到每日上限就不调模型，记一条「没记上」]")
h = Host({"extract": dict(CHEAP, daily_max=3)})
r = R.Runner(h)
for _ in range(3):
    run(r, said(h))
    h.t += 1
check(len(h.bridge.calls) == 3 and h.ledger.used("extract", now=h.t) == 3 and h.bridge.calls[0][0] == "cheap",
      f"上限 3：前三句照常调（用的是选的那个模型），账本记了 {h.ledger.used('extract', now=h.t)} 次")
LOGS.clear()
run(r, said(h))
ev = rejects(h)
check(len(h.bridge.calls) == 3, "回退检查：到上限了 → 第 4 句不调模型（以前没有上限，筛中一句调一次）")
check(ev and ev[-1]["cat"] == "quota" and ev[-1]["uk"] == h.masker.key("u", AMU) and ev[-1]["ck"] == h.masker.key("c", G1)
      and not re.search(r"\d", ev[-1]["uk"] + ev[-1]["ck"]) and "每日上限" in ev[-1]["text"],
      "记了一条「没记上」事件：cat=quota、打码的人键 uk / 对话键 ck（纯字母，没有原号）", ev[-1:])
check(not leaks(ev[-1]["text"]) and "阿*" in ev[-1]["text"], "那条事件的字里没有原号和名字（人写成「阿*」）", ev[-1]["text"])
for _ in range(3):
    run(r, said(h))
check(len(h.bridge.calls) == 3 and len(rejects(h, "quota")) == 1, "又筛中了 3 句：还是不调；同一个对话、同一种原因一小时只记一条事件（不刷满「最近发生的」）")
check(sum("每日上限" in x for x in LOGS) == 1 and any("不认" in x for x in LOGS), "日志：今天只说一次（说清楚到上限以后这句不认）", LOGS)
check(h.spend.skipped("extract", h.t).get("quota") == 4, f"今天跳过了几次照样数着（体检用）：{h.spend.skipped('extract', h.t)}")
v = h.spend.view("extract", 3, h.t, hourly_max=30)
check(v["used"] == 3 and v["max"] == 3 and v["skipped"].get("quota") == 4 and v["name"] == "认它答应了什么", "给面板 / 体检的数：用了几次、上限、跳过了几次", v)

print("\n[2 同一个对话每小时上限：别的对话照常，过一小时恢复]")
h = Host({"extract": dict(CHEAP, daily_max=100, per_conv_hour=2)})
r = R.Runner(h)
for _ in range(3):
    run(r, said(h, conv=G1))
    h.t += 60
check(len(h.bridge.calls) == 2 and rejects(h, "quota") and "每小时上限" in rejects(h, "quota")[-1]["text"],
      "同一个对话一小时里第 3 句：不调，记成到上限（每小时）", rejects(h)[-1:])
run(r, said(h, conv=G2, uid=XC))
check(len(h.bridge.calls) == 3, "别的对话照常调（每个对话各算各的）")
h.t += 3600
run(r, said(h, conv=G1))
check(len(h.bridge.calls) == 4, "过了一小时：这个对话又能调了")

print("\n[3 填 0 = 这一处不调模型（不是「不限」）]")
h = Host({"extract": dict(CHEAP, daily_max=0)})
r = R.Runner(h)
run(r, said(h))
check(not h.bridge.calls and rejects(h, "off") and "填了 0" in rejects(h, "off")[-1]["text"], "抽取每日上限填 0：一次都不调（记一条 cat=off）", rejects(h))
h = Host({"extract": dict(CHEAP, per_conv_hour=0)})
r = R.Runner(h)
run(r, said(h))
check(not h.bridge.calls and rejects(h, "off"), "每个对话每小时填 0：也是不调")
sp = SP.Spend(None, {})
r0 = sp.take("speak", 0)
check(r0[0] is False and r0[2] == "off" and sp.take("speak", 5)[0], "到点那句填 0：不调；没给账本（假宿主）：不限", r0)

print("\n[4 失败不扣名额；连续失败 5 次停 10 分钟，到点恢复]")
h = Host({"extract": dict(CHEAP, daily_max=3, per_conv_hour=2)})
r = R.Runner(h)
h.bridge.fail = True
for _ in range(4):
    run(r, said(h))
    h.t += 10
check(len(h.bridge.calls) == 4 and h.ledger.used("extract", now=h.t) == 0 and h.ledger.used("extract", now=h.t, what="fail") == 4,
      "失败了 4 次：一个名额都没扣（每日 3、每小时 2 都还在），失败记了 4 次",
      (h.ledger.used("extract", now=h.t), h.ledger.used("extract", now=h.t, what="fail")))
check(not h.spend.tripped("extract", h.t) and not rejects(h), "4 次还没到熔断；失败的不记「没记上」（日志里有）")
run(r, said(h))
check(h.spend.tripped("extract", h.t) and any("连着失败了 5 次" in x for x in LOGS), "连续失败第 5 次：熔断（日志说一声）")
run(r, said(h))
check(len(h.bridge.calls) == 5 and rejects(h, "trip"), "熔断期间：不调模型，记一条 cat=trip", rejects(h)[-1:])
check(not h.spend.tripped("speak", h.t), "熔断只管抽取这一处：到点那句不受连累")
h.t += 601
h.bridge.fail = False
run(r, said(h))
check(len(h.bridge.calls) == 6 and h.ledger.used("extract", now=h.t) == 1 and not h.spend.tripped("extract", h.t),
      "10 分钟后：恢复，照常调（失败没占「每小时 2 次」，这一小时里照样调得动）")
check(h.store.data["stats"]["trip"]["extract"]["n"] == 0, "成功一次：连续失败清零")
h.bridge.fail = True
for _ in range(5):
    run(r, said(h, conv=G2, uid=XC))
check(h.spend.tripped("extract", h.t), "又连着失败 5 次：再停")
h.t += 601
run(r, said(h, conv=G2, uid=XC))
check(h.spend.tripped("extract", h.t) and len(h.bridge.calls) == 12, "恢复后的第一次又失败：马上再停 10 分钟（不用再攒 5 次）")

print("\n[5 重新读存档：今天的次数、熔断都还在（重启不清零）]")
p = TMP / "restart.json"
h = Host({"extract": dict(CHEAP)}, path=p)
r = R.Runner(h)
run(r, said(h))
run(r, said(h))
for _ in range(5):
    h.spend.take("speak", 200, now=h.t)
    h.spend.done("speak", False, now=h.t)
check(h.spend.tripped("speak", h.t), "（准备）到点那句连着失败 5 次：停着")
h.store.save(force=True)
st2 = ST.Store(p)
led2 = FK.CostLedger(st2, clock=FK.Clock(override="Asia/Shanghai"))
sp2 = SP.Spend(led2, st2.data["stats"], mark=st2.mark, day=led2.day)
check(led2.used("extract", now=h.t) == 2 and sp2.tripped("speak", h.t) and led2.used("speak", now=h.t) == 0,
      "重启（重新读存档）：抽取今天用了 2 次还记着、到点那句还停着、失败的没算进次数",
      (led2.used("extract", now=h.t), sp2.tripped("speak", h.t)))
raw = p.read_text(encoding="utf-8")
check(not leaks(raw.split('"ledger"', 1)[-1].split('"table"', 1)[0]) and "ledger" in json.loads(raw),
      "账本存在 promise.json 的 ledger 节里；里面的对话键是编码，没有原号")

print("\n[6 按插件的时区换天]")
for tz_name, second_ok in (("UTC+9", True), ("Asia/Shanghai", False)):
    h = Host({"extract": dict(CHEAP, daily_max=1)}, tz_name=tz_name)
    r = R.Runner(h)
    h.t = at(2026, 11, 8, 22, 50)  # 北京 22:50（东京 23:50）
    run(r, said(h))
    h.t = at(2026, 11, 8, 23, 5)  # 北京 23:05（东京已经是第二天 00:05）
    run(r, said(h))
    check(len(h.bridge.calls) == (2 if second_ok else 1),
          f"时区 {tz_name}：北京 22:50 调了一次（上限 1），23:05 " + ("在东京已经是第二天 → 又能调" if second_ok else "在北京还是同一天 → 不调"),
          len(h.bridge.calls))
h.t = at(2026, 11, 9, 0, 5)
run(r, said(h))
check(len(h.bridge.calls) == 2, "北京过了零点：第二天的名额")

print("\n[7 抽取模型留空（用的是对话模型）：没改过的每日上限按 100 算]")
cases = [({}, 100), ({"provider_id": "cheap"}, 300), ({"daily_max": 250}, 250), ({"daily_max": 300, "provider_id": ""}, 100),
         ({"daily_max": -5, "provider_id": "cheap"}, 0), ({"daily_max": "乱填", "provider_id": "cheap"}, 300), ({"daily_max": 99999}, 9999)]
got = [R.Runner(Host({"extract": c})).extract_daily() for c, _ in cases]
check(got == [w for _, w in cases], "留空 + 没改过 → 100；选了模型 → 300；改过的照用；负数 → 0（不调）、乱填 → 默认、太大夹到 9999", got)
check(R.Runner(Host()).per_conv_hour() == 30 and R.Runner(Host({"tasks": {"speak_provider_id": "cheap"}})).speak_daily() == 200
      and R.Runner(Host({"tasks": {"speak_daily_max": 0}})).speak_daily() == 0,
      "另外两个上限的默认：每个对话每小时 30、到点那句每天 200（选了到点那句的模型时）")
cases = [({}, 100), ({"speak_provider_id": "cheap"}, 200), ({"speak_daily_max": 150}, 150), ({"speak_daily_max": 200, "speak_provider_id": " "}, 100)]
got = [R.Runner(Host({"tasks": c})).speak_daily() for c, _ in cases]
check(got == [w for _, w in cases] and R.Runner(Host())._speak_daily() == (100, True),
      "（11-27 复查 9）到点那句的模型留空（用这个对话正在用的模型）+ 上限没改过 → 按 100 算；选了模型 → 200；改过的照用", got)
h = Host({})
r = R.Runner(h)
for _ in range(101):
    run(r, said(h))
    h.t += 120
check(len(h.bridge.calls) == 100 and h.bridge.calls[0][0] == "chat", "用对话模型抽取：一天调到 100 次就停")
check(rejects(h, "quota") and "抽取模型留空" in rejects(h, "quota")[-1]["text"] and any("抽取模型留空" in x for x in LOGS),
      "到上限的原因写着「抽取模型留空，没改过的上限按 100 算」（配置里看到的是 300，别让人糊涂）", rejects(h, "quota")[-1:])
h = Host({"extract": {"daily_max": 1}})
r = R.Runner(h)
run(r, said(h))
run(r, said(h))
check(rejects(h, "quota") and "抽取模型留空" not in rejects(h, "quota")[-1]["text"], "自己改过上限的：原因里不多那一句")

print("\n[8 记 token：拿得到 usage 记真的，拿不到按字数估]")


class Usage:
    input_other, input_cached, output = 100, 20, 30


class Resp:
    usage = Usage()
    completion_text = EMPTY


class Reply(str):
    resp = None


def with_usage(prompt):
    s = Reply(EMPTY)
    s.resp = Resp()
    return s


h = Host({"extract": dict(CHEAP)})
r = R.Runner(h)
h.bridge.reply = with_usage
run(r, said(h))
by = h.ledger.stats(now=h.t)["by"]["extract"]
check(h.ledger.used("extract", now=h.t, what="tokens") == 150 and by["hit"] == 20 and by["est"] == 0, "模型回的带着 usage：记真的 token（输入 100、命中缓存 20、输出 30）", by)
h.bridge.reply = EMPTY
run(r, said(h))
by = h.ledger.stats(now=h.t)["by"]["extract"]
check(by["calls"] == 2 and by["est"] == 1 and by["in"] > 100, "回的是普通字（拿不到 usage）：按字数估，标着「估」", by)
check("认它答应了什么 2 次" in h.ledger.summary(now=h.t, names=SP.NAMES), "账本一句话：今天认它答应了什么几次（给面板 / 体检）", h.ledger.summary(now=h.t, names=SP.NAMES))

print("\n[9 账本自己出错：保守起见不调]")


class BadLedger:
    def used(self, *a, **k):
        raise RuntimeError("坏了")


sp = SP.Spend(BadLedger(), {})
ok, why, cat = sp.take("extract", 300, now=NOW)
check(not ok and cat == "error", "账本出错：这次不调（花钱可控，不放开）", (ok, why, cat))

print("\n[10 预览到点那句（promise-C7）：自己每天 20 次，另外也算进到点那句的总数（pool / under）]")
POOL = ("speak", "preview")
h = Host()
sp = h.spend


def take_preview(n_speak_max):
    return sp.take("preview", 20, now=h.t, under=("speak", n_speak_max, POOL))


ok, why, cat = take_preview(3)
sp.done("preview", True, now=h.t)
check(ok and h.ledger.used("preview", now=h.t) == 1 and h.ledger.used("speak", now=h.t) == 0, "预览记在自己名下（不在到点那句名下重复记钱）")
v = sp.view("speak", 3, h.t, pool=POOL)
check(v["used"] == 1 and v["own"] == 0 and v["pool"] == list(POOL), "到点那句的「今天用了几次」数的是两样合起来的（own 是自己名下的）", v)
for _ in range(2):
    sp.take("speak", 3, now=h.t, pool=POOL)
    sp.done("speak", True, now=h.t)
ok, why, cat = sp.take("speak", 3, now=h.t, pool=POOL)
check(not ok and cat == "quota" and "含预览提醒的那句话" in why, "提醒那句 2 次 + 预览 1 次 = 3：提醒那句到上限（原因写着含预览）", why)
ok, why, cat = take_preview(3)
check(not ok and cat == "quota" and "也算在里面" in why and h.ledger.used("preview", now=h.t) == 1, "预览也不行了：到点那句的总数满了", why)
ok, _, cat = take_preview(0)
check(not ok and cat == "off", "到点那句填了 0：预览也不调（off）")
h2 = Host()
for _ in range(20):
    h2.spend.take("preview", 20, now=h2.t, under=("speak", 200, POOL))
    h2.spend.done("preview", True, now=h2.t)
ok, why, cat = h2.spend.take("preview", 20, now=h2.t, under=("speak", 200, POOL))
check(not ok and cat == "quota" and "预览提醒的那句话今天已经调了 20 次" in why and h2.spend.take("speak", 200, now=h2.t, pool=POOL)[0],
      "预览自己每天 20 次用完：不能再预览；到点那句照常（200 里才用了 20）", why)
h3 = Host()
for _ in range(5):
    h3.spend.take("speak", 200, now=h3.t, pool=POOL)
    h3.spend.done("speak", False, now=h3.t)
ok, why, cat = h3.spend.take("preview", 20, now=h3.t, under=("speak", 200, POOL))
check(not ok and cat == "trip" and "正停着" in why, "到点那句连着失败停着（熔断）：预览也先不调", why)
h4 = Host()
for _ in range(5):
    h4.spend.take("preview", 20, now=h4.t, under=("speak", 200, POOL))
    h4.spend.done("preview", False, now=h4.t)
check(h4.spend.tripped("preview", h4.t) and not h4.spend.tripped("speak", h4.t) and h4.spend.take("speak", 200, now=h4.t, pool=POOL)[0],
      "预览连着失败 5 次：只停预览，真到点那句不受连累；失败的不算次数", h4.ledger.used("preview", now=h4.t))
check(SP.NAMES == {"extract": "认它答应了什么", "speak": "提醒时说的那句话", "preview": "预览提醒的那句话"} and "preview" in SP.AFTER,
      "账本里的名字（v0.3.0 换成大白话）：认它答应了什么 / 提醒时说的那句话 / 预览提醒的那句话（面板 / 体检显示）")

shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
