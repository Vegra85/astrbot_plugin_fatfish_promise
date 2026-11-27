#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""体检的单测（第 8 批，不用装 AstrBot）：python tests/test_checkup.py [插件目录 默认上一层]
测 core/checkup.py（纯函数）和 core/yields.py（让路表，纯数据）：
  - 每条规则触发 / 不触发各一例；每一项字段齐全、status 只有 error / warn / ok / skip；
  - 每个 plugin: 引用在 _conf_schema.json 里真有、中文名一字不差、高级项带「（先打开「显示高级项」）」（这里按 WebUI 的显示规则另算一遍）；
  - 一项抛错 → 只有那一项变 skip，别的照出；
  - to_chat：群里最多 6 条、错误在前、多的写「还有 N 条，去面板看」、没有测试号码、不靠 emoji；scope 只给全局的 + 本群的；
  - to_log：只有问题行 + 一行汇总；head_line：「/说到做到」第一行；
  - 让路表每条字段齐全，只认装了并启用的（fishkit.find_installed）；「哪里不对」表里写的改哪项都是真的配置中文名；
  - （11-27 文档阶段，[15]）README 用的两张表：faq_md()（第一行「装了没反应」、最后一行指向体检）、yields.md()，跟面板同一份。
版本号从 metadata.yaml 读（不写死）。号码只用编的 5 位以内的数（群 7001、人 10001 / 90009），名字也是编的。"""

import json
import re
import sys
import types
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
from core import checkup as ck  # noqa: E402
from core import clock as cl  # noqa: E402
from core import yields as yd  # noqa: E402

RES = []
BJ = cl.BEIJING
NOW = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
# 版本号从 metadata.yaml 读（统一做法六.5：单测里不写死版本号），体检里的写法不带 v（main.py 的 VERSION）
VER = re.search(r"(?m)^version:\s*\"?v?(\d+\.\d+\.\d+)", (d / "metadata.yaml").read_text(encoding="utf-8")).group(1)
RAW = re.compile(r"(?<!\d)(?:7001|7002|10001|20002|90009)(?!\d)")
NAMES = ("阿木", "小橙", "老王")
EMOJI = re.compile("[" + chr(0x1F300) + "-" + chr(0x1FAFF) + chr(0x2600) + "-" + chr(0x27BF) + "]")
G1 = "group:群#abcd"


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


def conf(**over):
    """本插件配置：配置说明里的默认值，再盖上 over（{分组: {键: 值}}）"""
    out = {}
    for g, spec in SCHEMA.items():
        if isinstance(spec, dict) and spec.get("type") == "object":
            out[g] = {k: s.get("default") for k, s in spec["items"].items() if k != "show_advanced"}
    for g, kv in over.items():
        out.setdefault(g, {}).update(kv)
    return out


def view(used, mx, hourly=None, **kw):
    v = {"name": kw.pop("name", "抽取"), "used": used, "max": mx, "fails": 0, "streak": 0, "trip_until": 0, "skipped": {}}
    if hourly is not None:
        v["hourly_max"] = hourly
    v.update(kw)
    return v


def base(**over):
    """什么问题都没有的一份输入（抽取、到点那句都选了便宜模型、QQ 连着、AstrBot 设置都没打架）。
    （11-27 复查）到点那句留空 = 用对话模型，现在也标黄（统一做法一.3 第 3 条）：「什么问题都没有」得两处都选了"""
    inp = {
        "plugin": "astrbot_plugin_fatfish_promise", "name": "鱼力max · 说到做到", "version": VER, "astrbot": "4.29.4",
        "now": NOW, "tz": BJ, "schema": SCHEMA, "conf": conf(extract={"provider_id": "cheap"}, tasks={"speak_provider_id": "cheap"}),
        "booting": False,
        "profiles": [("默认", {"admins_id": ["astrbot", "90009"]})],
        "caps": {"steering": "same_sender", "run_end_reason": False, "agent_service": False}, "textpart": True, "web": True,
        "platforms": [{"name": "aiocqhttp", "id": "napcat", "connected": True}, {"name": "webchat", "id": "webchat", "connected": None}],
        "models": {"extract": {"configured": "cheap", "id": "cheap", "model": "deepseek-chat", "exists": True},
                   "speak": {"configured": "cheap", "id": "cheap", "model": "deepseek-chat", "exists": True},
                   "chat": {"id": "main", "model": "deepseek-chat"}, "count": 2},
        "spend": {"extract": view(3, 300, hourly=30), "speak": view(1, 200, name="到点那句"), "extract_on_chat_model": False},
        "store": {"loaded_from": "ok", "backup_day": "", "problem": "", "readonly": False, "saved_at": NOW - 60},
        "tzinfo": {"name": "Asia/Shanghai", "label": "北京时间", "from": "astrbot", "ok": True, "offset": 480, "astrbot_label": "北京时间",
                   "astrbot_offset": 480},
        "yields": [], "family": {"aiguard": True, "alive": True, "groupadmin": True}, "events": [],
        "tasks": {"on": True, "pending": 1, "paused": 0, "promises": 0, "missed": 0, "next_due": NOW + 3600},
        "send_fail": {}, "risk": [], "speak_last": None, "sessions": [],
    }
    inp.update(over)
    return inp


def run(fn, **over):
    """只跑一条规则 → 它出的那几项"""
    return fn(base(**over))


def one(fn, **over):
    got = run(fn, **over)
    return got[0] if got else {}


def leaks(s):
    s = str(s)
    return RAW.findall(s) + [n for n in NAMES if n in s]


def prof(**cfg):
    return [("默认", dict({"admins_id": ["astrbot", "90009"]}, **cfg))]


print("[1 结构：每一项字段齐全、status 只有四种；什么问题都没有时一个错误 / 警告都没有]")
res = ck.run_all(base())
items = res["items"]
check(items and all(ck.valid(x) and set(x) == set(ck.KEYS) for x in items), f"{len(items)} 项都是三.2 的结构（id / group / status / title / now / why / fix / where / ref / scope）",
      [x for x in items if not ck.valid(x)][:2])
check({x["status"] for x in items} <= set(ck.STATUSES) and set(ck.STATUSES) == {"error", "warn", "ok", "skip"}, "status 只有 error / warn / ok / skip")
check(len({x["id"] for x in items}) == len(items), "id 不重复", [x["id"] for x in items])
check(res["summary"] == {"error": 0, "warn": 0, "ok": len(items), "skip": 0} and res["version"] == f"v{VER}" and res["astrbot"] == "4.29.4"
      and res["plugin"] == "astrbot_plugin_fatfish_promise" and res["at"] == int(NOW), "什么问题都没有：全是正常；头上的插件名 / 版本 / AstrBot / 时间都在",
      res["summary"])
check(all(x["scope"] == "global" for x in items), "没有按群的项时全是 global")
check(ck.summary_text(res["summary"]).startswith("全部正常") and ck.head_line(res) == "体检：全部正常", "全过：「全部正常」", ck.summary_text(res["summary"]))
check(not leaks(json.dumps(res, ensure_ascii=False)), "整份结果里没有测试号码、名字")

print("\n[2 版本、总开关、QQ 平台、会话开关]")
check(one(ck.r_astrbot)["status"] == "ok" and one(ck.r_astrbot, astrbot="4.30.0-beta.2")["status"] == "ok"
      and one(ck.r_astrbot, astrbot="4.30.0b2")["status"] == "ok", "测过的版本（4.29.4、4.30.0-beta.2 / 4.30.0b2）：正常")
x = one(ck.r_astrbot, astrbot="4.29.2")
check(x["status"] == "warn" and "决策模型" in x["why"] and "不受影响" in x["why"], "4.29.0～4.29.3：警告「没测过」，写明没有决策模型（说到做到不用，不受影响）", x)
check(one(ck.r_astrbot, astrbot="4.31.0")["status"] == "warn" and one(ck.r_astrbot, astrbot="")["status"] == "skip",
      "别的版本：警告「没测过」；拿不到版本号：查不了")
check(one(ck.r_switch)["status"] == "ok" and "所有群" in one(ck.r_switch)["now"], "总开关开着：正常（写着管哪些群、私聊管不管）")
x = one(ck.r_switch, conf=conf(basic={"enabled": False}))
check(x["status"] == "warn" and x["ref"] == "plugin:basic.enabled", "总开关关着：警告（指向「开启 鱼力max · 说到做到」）", x)
x = one(ck.r_switch, conf=conf(tasks={"enable": False}, hold={"enable": False}))
check(x["status"] == "warn" and "都关着" in x["title"], "到点的事和约束都关着：警告", x)
x = one(ck.r_switch, conf=conf(basic={"groups": ["7001", "7002"]}))
check(x["status"] == "ok" and "只在 2 个群" in x["now"] and not leaks(x), "只在这些群管：写个数，不写群号", x)
check(one(ck.r_platform)["status"] == "ok" and "1/1" in one(ck.r_platform)["now"], "QQ 连着：正常")
x = one(ck.r_platform, platforms=[{"name": "webchat", "id": "webchat", "connected": None}])
check(x["status"] == "error" and "aiocqhttp" in x["title"], "没有 aiocqhttp 平台：错误（说到做到只支持 QQ）", x)
x = one(ck.r_platform, platforms=[{"name": "aiocqhttp", "id": "napcat", "connected": False}])
check(x["status"] == "warn" and "没连上" in x["title"] and "宽限" in x["why"], "QQ 平台在、没连上：警告（到点的事等连上再发）", x)
check(one(ck.r_platform, platforms=[{"name": "aiocqhttp", "id": "napcat", "connected": None}])["status"] == "ok",
      "看不出连没连上：不报（到点那一下会再看）")
check(one(ck.r_platform, booting=True)["status"] == "skip" and one(ck.r_platform, platforms=None)["status"] == "skip",
      "AstrBot 还在启动 / 拿不到平台列表：查不了")
check(one(ck.r_sessions)["status"] == "ok" and one(ck.r_sessions, sessions=None)["status"] == "skip", "没有要到点去发的事：正常；读不到：查不了")
ss = [{"where": "群#abcd", "scene": "group", "ok_send": False, "ok_llm": True, "why": "这个会话里插件被关了"},
      {"where": "群#efgh", "scene": "group", "ok_send": True, "ok_llm": False, "why": "这个会话关了 AI"},
      {"where": "私聊（人#ijkl）", "scene": "private", "ok_send": False, "ok_llm": True, "why": "这个会话被停用了"},
      {"where": "群#mnop", "scene": "group", "ok_send": True, "ok_llm": True, "why": ""}]
got = run(ck.r_sessions, sessions=ss)
check(len(got) == 3 and got[0]["status"] == "warn" and got[0]["scope"] == G1 and "发不了" in got[0]["title"]
      and got[1]["scope"] == "group:群#efgh" and "关了 AI" in got[1]["title"] and "系统提示" in got[1]["why"],
      "群里的会话关了本插件 / 关了 AI：各一条警告，只给那个群看（scope group:群#xxxx）", got)
check(got[2]["scope"] == "global" and "1 个私聊" in got[2]["title"] and "人#" not in json.dumps(got[2], ensure_ascii=False),
      "私聊的合成一条全局的（只写个数，不写是谁）", got[2])
check(one(ck.r_sessions, sessions=ss[3:])["status"] == "ok", "都能发：正常")

print("\n[3 能力（4.30 追加输入、报错识别、会话开关走哪一路）]")
caps = {x["id"]: x for x in run(ck.r_caps)}
check(set(caps) == {"caps.inject", "caps.web", "caps.steering", "caps.errors", "caps.session"} and all(x["status"] == "ok" for x in caps.values()),
      "都有：五项正常", list(caps))
check("4.29.4" in caps["caps.steering"]["title"] and "到点提醒不走流水线" in caps["caps.steering"]["why"]
      and "不受追加输入影响" in caps["caps.steering"]["why"], "追加输入 4.29.4 这一路；写明「到点提醒不走流水线，不受追加输入影响」", caps["caps.steering"])
caps = {x["id"]: x for x in run(ck.r_caps, caps={"steering": "any_sender", "run_end_reason": True, "agent_service": True})}
check("4.30" in caps["caps.steering"]["title"] and "入口" in caps["caps.steering"]["why"] and "不受追加输入影响" in caps["caps.steering"]["why"]
      and "4.30" in caps["caps.errors"]["title"] and "4.30" in caps["caps.session"]["title"] and "id_blacklist" in caps["caps.session"]["why"],
      "4.30：追加输入走 any_sender（入口就挡）、报错识别走 run_end_reason、会话开关读会话覆盖（三个键）", caps)
check(run(ck.r_caps, caps={})[2]["status"] == "ok" and "认不出" in run(ck.r_caps, caps={})[2]["title"], "认不出追加输入的规则：照样正常（入口闸门两种都挡）")
st430 = {x["id"]: x for x in run(ck.r_caps, caps={"steering": "any_sender"})}["caps.steering"]
check("agent_stop_requested" in st430["why"] and "主动回复" in st430["why"] and "并进来" in st430["why"] and "到点的事" in st430["why"]
      and "并进去之前就拦下" not in st430["why"],
      "（11-27 复查 13 / 15）4.30 那一行照实写：挡下的另设 agent_stop_requested（主动回复那条路也不被并进去）；没挡的别人的话照样会并进来，"
      "那一轮只认约束（以前写「并进去之前就拦下」）", st430)
check(ck.reject_class("skip", "mixed") == "mixed" and "mixed" in ck.REJECT_ORDER and "混进了别人的话" in ck.reason_label("skip", "mixed"),
      "「混进了别人的话」是一类没记上的原因（面板 / 体检 / 「/说到做到」按它分）")
caps = {x["id"]: x for x in run(ck.r_caps, textpart=False, web=False)}
check(caps["caps.inject"]["status"] == "error" and caps["caps.web"]["status"] == "warn", "拿不到本轮临时段：错误；没有面板接口：警告", caps)

print("\n[4 模型：抽取留空标黄、像思考模型再标黄、填的找不到是错误（promise-15 第 3 点）]")
for name, yes in (("deepseek-reasoner", True), ("deepseek-r1", True), ("o1-mini", True), ("o3", True), ("gemini-2.5-flash-thinking", True),
                  ("deepseek-chat", False), ("gpt-4o-mini", False), ("qwen-turbo", False), ("r10-model", False), ("pro1", False)):
    check(ck.thinking_like(name) is yes, f"「{name}」{'像' if yes else '不像'}思考模型")
mo = {x["id"]: x for x in run(ck.r_models)}
check(mo["model.extract"]["status"] == "ok" and mo["model.speak"]["status"] == "ok", "抽取、到点那句都选了便宜的：都正常", mo)
models = lambda **kw: dict(base()["models"], **kw)  # noqa: E731
x = {i["id"]: i for i in run(ck.r_models, conf=conf(), models=models(extract={"configured": "", "id": "", "model": "", "exists": None}))}["model.extract"]
check(x["status"] == "warn" and "对话模型" in x["title"] and "100" in x["why"] and x["ref"] == "plugin:extract.provider_id" and "思考" not in x["title"],
      "抽取模型留空：警告（往往最贵；没改过的上限按 100 算），指向「抽取用哪个模型」", x)
x = {i["id"]: i for i in run(ck.r_models, conf=conf(), models=models(extract={"configured": "", "id": "", "model": "", "exists": None},
                                                                      chat={"id": "main", "model": "deepseek-reasoner"}))}["model.extract"]
check(x["status"] == "warn" and "像思考模型" in x["title"] and "十几秒" in x["why"], "留空 + 对话模型像思考模型：警告里写明像思考模型", x)
x = {i["id"]: i for i in run(ck.r_models, models=models(extract={"configured": "gone", "id": "gone", "model": "", "exists": False}))}["model.extract"]
check(x["status"] == "error" and "找不到" in x["title"], "填的抽取模型不在模型列表里：错误", x)
x = {i["id"]: i for i in run(ck.r_models, models=models(extract={"configured": "deep", "id": "deep", "model": "deepseek-reasoner", "exists": True}))}
check(x["model.extract"]["status"] == "warn" and "像思考模型" in x["model.extract"]["title"], "选的抽取模型像思考模型：警告", x["model.extract"])
x = {i["id"]: i for i in run(ck.r_models, booting=True)}
check(x["model.extract"]["status"] == "skip" and "model.none" not in x, "还在启动（模型还没加载）：填了的先不判找不找得到", x)
x = {i["id"]: i for i in run(ck.r_models, models=models(count=0))}
check(x["model.none"]["status"] == "error", "AstrBot 一个模型都没有：错误", x.get("model.none"))
x = {i["id"]: i for i in run(ck.r_models, models=models(speak={"configured": "gone", "id": "gone", "model": "", "exists": False}))}["model.speak"]
check(x["status"] == "error" and "系统提示" in x["why"], "填的到点那句模型找不到：错误（到点改发系统提示）", x)
NO_SPEAK = {"configured": "", "id": "", "model": "", "exists": None}
x = {i["id"]: i for i in run(ck.r_models, models=models(speak=NO_SPEAK, chat={"id": "main", "model": "kimi-k2-thinking"}))}["model.speak"]
check(x["status"] == "warn" and x["ref"] == "plugin:tasks.speak_provider_id" and "像思考模型" in x["title"], "到点那句用对话模型、它像思考模型：警告", x)
x = {i["id"]: i for i in run(ck.r_models, models=models(speak=NO_SPEAK))}["model.speak"]
check(x["status"] == "warn" and "在用对话模型" in x["title"] and "便宜" in x["title"] and "100" in x["why"] and "人格照旧" in x["why"]
      and x["ref"] == "plugin:tasks.speak_provider_id",
      "（11-27 复查 9）到点那句留空 = 用对话模型（不像思考也一样）：警告「建议选一个便宜的」，写明没改过的上限按 100 算、换模型人格照旧", x)
x = one(ck.r_spend_speak, spend={"extract": view(1, 300, hourly=30), "speak": view(3, 100, name="到点那句"), "speak_on_chat_model": True})
check("按 100 算" in x["now"] and "到点那句的模型留空" in x["now"], "到点那句的模型留空、上限没改过：花费那一项写明按 100 算", x)

print("\n[5 花费：今天 次数 / 上限、到上限以后会怎样、填 0、熔断]")
x = one(ck.r_spend_extract)
check(x["status"] == "ok" and "3/300" in x["title"] and "到上限以后" in x["why"] and "不认" in x["why"] and "每小时最多 30 次" in x["now"],
      "抽取 3/300：正常，写着到上限以后筛中的话不认、每个对话每小时上限", x)
x = one(ck.r_spend_extract, spend=dict(base()["spend"], extract=view(300, 300, hourly=30)))
check(x["status"] == "warn" and "用完了" in x["title"] and x["ref"] == "plugin:extract.daily_max", "到上限：警告，指向「抽取每天最多调几次模型」", x)
x = one(ck.r_spend_extract, spend=dict(base()["spend"], extract=view(0, 0, hourly=30)))
check(x["status"] == "warn" and "填了 0" in x["title"] and "不调模型" in x["why"], "填 0：警告「这一处不调模型」（不是「不限」）", x)
x = one(ck.r_spend_extract, spend=dict(base()["spend"], extract=view(1, 300, hourly=0)))
check(x["status"] == "warn" and "填了 0" in x["title"], "每小时上限填 0：一样不调模型", x)
x = one(ck.r_spend_extract, spend=dict(base()["spend"], extract=view(5, 300, hourly=30, trip_until=NOW + 300, fails=5)))
check(x["status"] == "warn" and "停着" in x["title"] and "15:05" in x["now"] and x["ref"] == "plugin:extract.provider_id", "连着失败熔断着：警告、写停到几点、指向抽取模型", x)
x = one(ck.r_spend_extract, spend={"extract": view(100, 100, hourly=30), "speak": view(0, 200), "extract_on_chat_model": True})
check("按 100 算" in x["now"], "抽取模型留空、上限没改过：写明按 100 算", x)
x = one(ck.r_spend_speak, spend=dict(base()["spend"], speak=view(200, 200, name="到点那句")))
check(x["status"] == "warn" and "系统提示" in x["why"] and x["ref"] == "plugin:tasks.speak_daily_max", "到点那句到上限：警告（改发系统提示）", x)
check(one(ck.r_spend_speak)["status"] == "ok" and "预览也算在里面" in one(ck.r_spend_speak)["why"], "到点那句没到上限：正常（写着预览也算在里面）")
check(ck.run_all(base(spend=None))["summary"]["skip"] == 2, "拿不到花费：这两项查不了（不连累别的）")

print("\n[6 存档、时区]")
check(one(ck.r_store)["status"] == "ok" and "最近一次写盘" in one(ck.r_store)["now"], "存档能读能写：正常（写最近一次写盘时间）")
check(one(ck.r_store, store={"loaded_from": "missing", "saved_at": 0})["status"] == "ok", "新装还没写过：正常")
x = one(ck.r_store, store={"loaded_from": "backup", "backup_day": "11-26", "problem": "存档坏了，用备份恢复了", "saved_at": 0})
check(x["status"] == "warn" and "11-26" in x["title"], "用备份恢复了：警告", x)
check(one(ck.r_store, store={"loaded_from": "broken", "problem": "存档读不了"})["status"] == "error", "坏了、从空表开始：错误")
check(one(ck.r_store, store={"loaded_from": "unreadable", "readonly": True, "problem": "被占着"})["status"] == "error", "读不了（只读）：错误")
check(one(ck.r_tz)["status"] == "ok" and "跟 AstrBot" in one(ck.r_tz)["now"], "时区跟 AstrBot：正常")
x = one(ck.r_tz, tzinfo={"name": "Asia/Beijing", "label": "北京时间", "from": "plugin", "ok": False, "offset": 480})
check(x["status"] == "warn" and "认不出" in x["title"] and x["ref"] == "plugin:basic.tz", "认不出时区：警告（先按北京时间算），指向本插件的时区", x)
x = one(ck.r_tz, tzinfo={"name": "Asia/Tokyo", "label": "Asia/Tokyo", "from": "plugin", "ok": True, "offset": 540, "astrbot_label": "北京时间",
                         "astrbot_offset": 480})
check(x["status"] == "warn" and "不一样" in x["title"] and "UTC+9" in x["now"] and "UTC+8" in x["now"], "本插件填的时区跟 AstrBot 的差一个小时：警告", x)
check(one(ck.r_tz, tzinfo={"name": "UTC+8", "label": "北京时间", "from": "plugin", "ok": True, "offset": 480, "astrbot_offset": 480})["status"] == "ok",
      "名字不一样、偏移一样：不报")
LEG = {"name": "", "label": "服务器时间", "from": "legacy", "ok": True, "offset": 0, "server_offset": 0, "astrbot_name": "Asia/Shanghai",
       "astrbot_label": "北京时间", "astrbot_offset": 480}
x = one(ck.r_tz, tzinfo=LEG)
check(x["status"] == "warn" and "跟服务器" in x["title"] and "差 8 小时" in x["title"] and "local" in x["fix"] and "Asia/Shanghai" in x["fix"]
      and x["ref"] == "plugin:basic.tz" and "老版本" in x["why"],
      "（11-27 复查 5）老用户升级前清空过 basic.tz（以前 = 跟服务器）、服务器跟 AstrBot 差 8 小时：警告，写明要跟 AstrBot 填什么、要跟服务器填 local", x)
check(one(ck.r_tz, tzinfo=dict(LEG, offset=480, server_offset=480))["status"] == "ok", "照老意思跟服务器、但两边偏移一样：不报")
x = one(ck.r_tz, tzinfo={"name": "Asia/Shanghai", "label": "北京时间", "from": "astrbot", "ok": True, "offset": 480, "server_offset": 0,
                         "astrbot_label": "北京时间", "astrbot_offset": 480})
check(x["status"] == "ok" and "跟 AstrBot" in x["now"] and "差 8 小时" in x["now"] and "local" in x["why"],
      "留空跟 AstrBot、服务器在别的时区：正常（照新的意思算），写一句老版本的区别和「要跟服务器填 local」", x)
x = one(ck.r_tz, tzinfo={"name": "", "label": "服务器时间", "from": "server", "ok": True, "offset": 0, "server_offset": 0,
                         "astrbot_label": "北京时间", "astrbot_offset": 480})
check(x["status"] == "warn" and "不一样" in x["title"], "填了 local（跟服务器）、跟 AstrBot 差几个小时：跟填了别的时区一样警告", x)

print("\n[7 AstrBot 设置里会打架的（三.5：每份配置文件都查）]")
x = one(ck.r_streaming, profiles=prof(provider_settings={"streaming_response": True}))
check(x["status"] == "error" and x["ref"] == "astrbot:provider_settings.streaming_response" and "原文" in x["why"] and "流式输出" in x["where"],
      "流式输出开着：错误（发送前复查做不了、承诺改从模型原文认）", x)
check(one(ck.r_streaming, profiles=prof(provider_settings={"streaming_response": True, "unsupported_streaming_strategy": "turn_off"}))["status"] == "ok"
      and one(ck.r_streaming)["status"] == "ok", "开着但 QQ 上选了「关闭流式回复」/ 关着：正常")
got = run(ck.r_streaming, profiles=[("默认", {}), ("测试群专用", {"provider_settings": {"streaming_response": True}})])
check(len(got) == 1 and got[0]["id"] == "astrbot.streaming#1" and "配置文件「测试群专用」" in got[0]["title"], "两份配置文件：只报开着的那份、写明是哪份", got)
x = one(ck.r_output, profiles=prof(provider_tts_settings={"enable": True}, t2i=True))
check(x["status"] == "ok" and "语音回复" in x["now"] and "文转图" in x["now"] and "认得出" in x["title"], "TTS / 文转图开着：正常（第 3 批已兼容），写着开了哪些", x)
check(one(ck.r_cron)["status"] == "ok" and "让路" in one(ck.r_cron)["title"], "AstrBot 的定时任务开着 + 本插件让路开着：正常")
x = one(ck.r_cron, conf=conf(extract={"provider_id": "cheap"}, tasks={"yield_to_future_task": False}))
check(x["status"] == "warn" and x["ref"] == "plugin:tasks.yield_to_future_task" and "两次" in x["why"], "让路关着：警告（到点提醒两次），指向本插件那一项", x)
check(one(ck.r_cron, profiles=prof(provider_settings={"proactive_capability": {"add_cron_tools": False}}))["status"] == "ok"
      and "关着" in one(ck.r_cron, profiles=prof(provider_settings={"proactive_capability": {"add_cron_tools": False}}))["title"],
      "AstrBot 的定时任务关着：正常")
x = one(ck.r_mention, profiles=prof(platform_settings={"reply_with_mention": True}))
check(x["status"] == "ok" and "影响不到" in x["title"], "回复时 @ 发送人开着：影响不到 → 正常", x)
check(one(ck.r_mention)["status"] == "ok", "关着：正常")
check(one(ck.r_admins)["status"] == "ok" and "1 个 QQ 号" in one(ck.r_admins)["title"], "管理员 ID 里有数字 QQ：正常（只写个数）")
x = one(ck.r_admins, profiles=[("默认", {"admins_id": ["astrbot"]})])
check(x["status"] == "ok" and "不影响" in x["title"], "没有数字 QQ、默认档、群管能管事：正常（不影响）", x)
x = one(ck.r_admins, profiles=[("默认", {"admins_id": ["astrbot"]})], conf=conf(wake={"mode": "hard"}))
check(x["status"] == "warn" and "硬睡" in x["why"] and x["ref"] == "astrbot:admins_id", "没有数字 QQ + 硬睡档：警告", x)
x = one(ck.r_admins, profiles=[("默认", {"admins_id": ["astrbot"]})], conf=conf(basic={"group_admin_rights": False}))
check(x["status"] == "warn" and "全部 / 叫醒" in x["why"], "没有数字 QQ + 群管不能管事：警告（群里没人能用管理员指令）", x)
check(all(one(f, profiles=[])["status"] == "skip" for f in (ck.r_streaming, ck.r_output, ck.r_cron, ck.r_mention, ck.r_admins)),
      "拿不到 AstrBot 的配置：这几项查不了")

print("\n[8 让路（core/yields.py 同一份数据）、兄弟插件]")
y = {x["id"]: x for x in run(ck.r_yields)}
check("yield.none" in y and y["yield.family"]["status"] == "ok" and "装了 3 个" in y["yield.family"]["title"], "没装同类：一条「没装同类插件」；兄弟插件写装了几个", y)
y = {x["id"]: x for x in run(ck.r_yields, yields=[{"id": "reminder", "names": ["astrbot_plugin_reminder"]}, {"id": "shutup", "names": ["astrbot_plugin_shutup"]},
                                                  {"id": "proactive_chat", "names": ["astrbot_plugin_proactive_chat"]}])}
check(y["yield.reminder"]["status"] == "warn" and "重复提醒" in y["yield.reminder"]["title"] and "删除提醒" in y["yield.reminder"]["fix"],
      "装了提醒类：警告「可能重复提醒」，写着去对方哪里删", y["yield.reminder"])
check(y["yield.shutup"]["status"] == "ok" and "各管各" in y["yield.shutup"]["title"], "闭嘴类：正常（两套各管各的）", y["yield.shutup"])
check(y["yield.proactive_chat"]["status"] == "ok" and "挡下" in y["yield.proactive_chat"]["now"] and "yield.none" not in y,
      "主动开口类 + 本插件挡它开着：正常（约束期间挡下它的主动消息）", y["yield.proactive_chat"])
y = {x["id"]: x for x in run(ck.r_yields, yields=[{"id": "conversa", "names": ["astrbot_plugin_Conversa"]}],
                              conf=conf(extract={"provider_id": "cheap"}, hold={"block_others_proactive": False}))}
check(y["yield.conversa"]["status"] == "warn" and y["yield.conversa"]["ref"] == "plugin:hold.block_others_proactive",
      "主动开口类 + 本插件挡它关着：警告，指向「睡着 / 少说时，别的插件替它主动开口也挡下」", y["yield.conversa"])
CV = [{"id": "conversa", "names": ["astrbot_plugin_Conversa"]}]
y430 = {x["id"]: x for x in run(ck.r_yields, yields=CV, host={"cron_events": False})}["yield.conversa"]
y429 = {x["id"]: x for x in run(ck.r_yields, yields=CV, host={"cron_events": True})}["yield.conversa"]
check(y430["status"] == "warn" and "挡不到" in y430["now"] and "quiet_hours" in y430["fix"] and y429["status"] == "ok" and "挡下" in y429["now"],
      "（11-27 复查 16）Conversa：4.30（没有 astrbot.core.cron.events，它直接发）→ 警告「这一版挡不到」、写去它哪项设免打扰；4.29.4 → 正常（回话请求那一步停下）",
      (y430, y429))
check({x["id"]: x for x in run(ck.r_yields, yields=CV)}["yield.conversa"]["status"] == "ok", "看不出是哪一路（拿不到）：照旧按「挡得下」说")
y = {x["id"]: x for x in run(ck.r_yields, profiles=prof(provider_ltm_settings={"active_reply": {"enable": True}}), family={"aiguard": False})}
check(y["yield.active_reply"]["status"] == "ok" and y["yield.active_reply"]["ref"] == "astrbot:provider_ltm_settings.active_reply.enable"
      and "没装" in y["yield.family"]["now"] and "认 AI" in y["yield.family"]["now"], "AstrBot 主动回复开着：一条正常（约束期间也不接）；没装的兄弟写着没装会怎样",
      (y.get("yield.active_reply"), y["yield.family"]))
check(run(ck.r_yields, yields=[{"id": "future_task", "names": ["x"]}, {"id": "没有这一条", "names": ["x"]}])[0]["id"] == "yield.none",
      "不是别人家插件的条目 / 不认识的编号：不出让路项")
FIELDS = {"astrbot": ("key",), "family": ("star", "absent"), "plugin": ("needles",)}
bad = []
for e in yd.YIELDS:
    need = ("id", "kind", "cls", "label", "we", "why", "their", "level") + FIELDS.get(e.get("kind"), ("?",))
    if not all(e.get(k) for k in need) or e["kind"] not in yd.KINDS or e["cls"] not in yd.CLASSES or e["level"] not in yd.LEVELS:
        bad.append(e.get("id"))
check(not bad and len({e["id"] for e in yd.YIELDS}) == len(yd.YIELDS), f"让路表 {len(yd.YIELDS)} 条，每条字段齐全（关键字 → 我们怎么做 → 为什么 → 去对方哪项关）", bad)
want = {"future_task", "active_reply", "reminder", "instant_memo", "shutup", "quiet_mode", "polite_silence", "proactive_chat", "conversa", "qq_tools",
        "dynamic_life_state", "life_scheduler", "virtual_life", "angel_heart", "meme_manager", "aiguard", "alive", "groupadmin"}
check(want <= set(yd.BY_ID), "计划里的都在：future_task、提醒类、闭嘴类、主动开口类、作息类、天使之心、表情包管理、兄弟插件", want - set(yd.BY_ID))
norm = lambda s: re.sub("[^a-z0-9" + chr(0x4E00) + "-" + chr(0x9FFF) + "]", "", str(s).lower())  # noqa: E731  跟 fishkit.find_installed 一样
check(all(all(len(norm(n)) >= 3 for n in e["needles"]) for e in yd.plugins())
      and all(e["star"].startswith("astrbot_plugin_fatfish_") for e in yd.family()) and all("." in e["key"] for e in yd.YIELDS if e["kind"] == "astrbot"),
      "关键字至少 3 个字（fishkit 只认 3 个字以上）；兄弟插件按插件名；AstrBot 的按配置键")
check({e["cls"] for e in yd.YIELDS if e["level"] == "warn"} == {"remind"}, "只有提醒类是警告（可能重复提醒），别的都是「处理好了 / 只说一声」")
blob = json.dumps(yd.YIELDS, ensure_ascii=False)
check(not re.search(r"\d{6,}", blob) and "http" not in blob, "让路表里没有长数字、没有链接")
check([r["id"] for r in yd.rows()] == [e["id"] for e in yd.YIELDS] and all(set(r) >= {"label", "we", "why", "their"} for r in yd.rows()),
      "rows()（README 共存表、面板用）跟表是同一份")


class Star:
    def __init__(self, name, activated=True, display=""):
        self.name, self.root_dir_name, self.display_name, self.activated = name, name, display, activated


class Ctx:
    def __init__(self, stars):
        self.stars = stars

    def get_all_stars(self):
        return self.stars


ctx = Ctx([Star("astrbot_plugin_reminder"), Star("astrbot_plugin_shutup", activated=False), Star("astrbot_plugin_Conversa"),
           Star("astrbot_plugin_fatfish_alive"), Star("some_plugin", display="闭嘴模式")])
found = {e["id"]: fk.find_installed(ctx, e["needles"]) for e in yd.plugins()}
check(found["reminder"] == ["astrbot_plugin_reminder"] and found["conversa"] == ["astrbot_plugin_Conversa"] and not found["shutup"]
      and found["quiet_mode"] == ["some_plugin"] and not found["instant_memo"],
      "只认装了并启用的（fishkit.find_installed）：关着的闭嘴不算；名字大小写、显示名都认", found)

print("\n[9 说到做到自己的：最近没记上的（按原因分类，每类一句怎么办）、下一件、发送失败、人格]")
check(one(ck.r_rejects)["status"] == "ok" and "没有没记上" in one(ck.r_rejects)["title"], "最近没有没记上的：正常")
evs = [{"t": NOW - 600, "kind": "reject", "cat": "when"}, {"t": NOW - 500, "kind": "reject", "cat": "when"},
       {"t": NOW - 400, "kind": "reject", "cat": "full"}, {"t": NOW - 300, "kind": "reject", "cat": "timeout"},
       {"t": NOW - 290, "kind": "reject", "cat": "unparsable"}, {"t": NOW - 280, "kind": "skip", "cat": "ai"},
       {"t": NOW - 270, "kind": "yield", "cat": "future_task"}, {"t": NOW - 260, "kind": "reject", "cat": "quota"},
       {"t": NOW - 250, "kind": "reject", "cat": "trip"}, {"t": NOW - 240, "kind": "reject", "cat": "quote"},
       {"t": NOW - 230, "kind": "reject", "cat": "every"}, {"t": NOW - 220, "kind": "reject", "cat": "daily"}]
rj = {x["id"].rsplit(".", 1)[-1]: x for x in run(ck.r_rejects, events=evs)}
check(set(rj) == {"time", "full", "timeout", "unparsable", "ai", "future_task", "quota", "check", "every"}, "按原因分成几类", list(rj))
check(rj["time"]["status"] == "ok" and "时间没看懂（2 条）" in rj["time"]["title"] and rj["full"]["status"] == "warn" and "已满（2 条）" in rj["full"]["title"]
      and rj["timeout"]["status"] == "warn" and "抽取超时" in rj["timeout"]["title"] and "看不懂" in rj["unparsable"]["title"]
      and "别家 AI" in rj["ai"]["title"] and "AstrBot 定时任务" in rj["future_task"]["title"] and "额度到了（2 条）" in rj["quota"]["title"],
      "时间没看懂 / 已满 / 抽取超时 / 看不懂 / 对方是别家 AI / 让给 AstrBot 定时任务 / 额度到了：各一类、写着几条", {k: v["title"] for k, v in rj.items()})
check(all(x["fix"] and x["why"] for x in rj.values()) and rj["full"]["ref"] == "plugin:tasks.max_pending" and rj["timeout"]["ref"] == "plugin:extract.timeout_sec"
      and rj["quota"]["ref"] == "plugin:extract.daily_max" and rj["future_task"]["ref"] == "plugin:tasks.yield_to_future_task",
      "每类一句怎么办，能改配置的指向那一项")
check([x["id"] for x in run(ck.r_rejects, events=evs)][:3] == ["promise.rejects.full", "promise.rejects.quota", "promise.rejects.timeout"],
      "要动手的排前面（已满、额度、超时……），正常现象排后面")
check(ck.reason_label("reject", "when") == "时间没看懂" and ck.reason_label("yield", "future_task").startswith("让给了 AstrBot")
      and ck.reason_label("reject", "没见过") == "核对没通过" and ck.reason_label("skip", "ai") == "对方是别家 AI",
      "给本人看的原因：每种一句人话；认不出的 → 核对没通过")
x = one(ck.r_next)
check(x["status"] == "ok" and "今天 16:00" in x["title"] and "还没做的 1 件" in x["now"], "下一件到点的事：几点、还有几件", x)
check(one(ck.r_next, tasks={"on": True, "pending": 1, "next_due": NOW - 900})["status"] == "warn", "过点 15 分钟还没发出去：警告（正在重试）")
check("没有" in one(ck.r_next, tasks={"on": True, "pending": 0, "next_due": None})["title"]
      and "关着" in one(ck.r_next, tasks={"on": False})["title"], "没有要做的 / 到点的事关着：正常")
x = one(ck.r_send_fail, risk=[{"platform": "napcat", "until": NOW + 600, "hits": 0, "opens": 1}], send_fail={"risk": 2})
check(x["status"] == "warn" and "暂停着" in x["title"] and "15:10" in x["now"] and "QQ 风控 2 次" in x["now"], "QQ 风控暂停着：警告（暂停到几点、风控单独计）", x)
x = one(ck.r_send_fail, send_fail={"risk": 1, "offline": 2})
check(x["status"] == "warn" and "风控拦了 1 次" in x["title"] and "QQ 没连上 2 次" in x["now"], "今天被风控拦过：警告", x)
x = one(ck.r_send_fail, send_fail={"offline": 2, "refused": 1})
check(x["status"] == "warn" and "发送失败 3 次" in x["title"], "别的发送失败：警告（写着几次、什么原因）", x)
check(one(ck.r_send_fail)["status"] == "ok", "今天没有发送失败：正常")
check("还没写过" in one(ck.r_persona)["title"], "到点那句还没写过：写着到时候用这个对话的人格")
x = one(ck.r_persona, speak_last={"at": NOW - 60, "model": "cheap", "persona": "猫娘", "persona_how": "resolve_selected_persona(4.29)", "history": 4})
check(x["status"] == "ok" and "猫娘" in x["title"] and "带了 4 句聊天" in x["now"] and "会话管理" in x["why"], "到点那句上次用的人格、模型、带了几句聊天", x)
check("不用人格" in one(ck.r_persona, speak_last={"persona": "[%None]", "persona_how": "resolve_selected_persona(4.30)"})["title"],
      "[%None] = 这个对话设了不要人格")

print("\n[10 每个 plugin: 引用都在配置说明里、中文名一字不差、高级项带「（先打开「显示高级项」）」]")
MISSING = object()
TYPE_DEFAULT = {"bool": False, "int": 0, "float": 0.0, "string": "", "text": "", "list": [], "object": {}}


def default_of(items_, key):
    node = items_.get(key) if isinstance(items_, dict) else None
    if not isinstance(node, dict):
        return MISSING
    return node["default"] if "default" in node else TYPE_DEFAULT.get(node.get("type"), MISSING)


def shown(items_, node):
    """照 WebUI：同一层的 condition 全对上（类型也要一样）才显示"""
    for k, v in (node.get("condition") or {}).items():
        dv = default_of(items_, k)
        if dv is MISSING or type(dv) is not type(v) or dv != v:
            return False
    return not node.get("invisible")


def hidden(ref):
    g, _, k = ref.partition(".")
    grp = SCHEMA[g]
    return not (shown(SCHEMA, grp) and shown(grp["items"], grp["items"][k]))


trig = [  # 让每条带「改哪项」的规则都出一次
    base(), base(conf=conf(basic={"enabled": False})), base(conf=conf(tasks={"enable": False}, hold={"enable": False})),
    base(models=models(extract={"configured": "", "id": "", "model": "", "exists": None}, speak={"configured": "x", "id": "x", "exists": False})),
    base(spend={"extract": view(0, 0), "speak": view(9, 9, name="到点那句")}),
    base(spend={"extract": view(1, 300, trip_until=NOW + 60), "speak": view(1, 200, trip_until=NOW + 60, name="到点那句")}),
    base(tzinfo={"name": "x", "label": "x", "from": "plugin", "ok": False}), base(tzinfo={"name": "x", "label": "x", "from": "astrbot", "ok": False}),
    base(tzinfo={"name": "Asia/Tokyo", "label": "Asia/Tokyo", "from": "plugin", "ok": True, "offset": 540, "astrbot_offset": 480}),
    base(profiles=[("默认", {"admins_id": [], "provider_settings": {"streaming_response": True}, "platform_settings": {"reply_with_mention": True},
                            "provider_ltm_settings": {"active_reply": {"enable": True}}})], conf=conf(wake={"mode": "hard"}, tasks={"yield_to_future_task": False})),
    base(yields=[{"id": "conversa", "names": ["x"]}], conf=conf(hold={"block_others_proactive": False})),
    base(events=evs, risk=[{"until": NOW + 60}], send_fail={"risk": 1}),
]
every = [x for i in trig for x in ck.run_all(i)["items"]] + [ck.here_item("群#abcd", "不在名单里", SCHEMA)]
prefs = sorted({x["ref"] for x in every if x["ref"].startswith("plugin:")})
bad = []
for x in every:
    r = x["ref"]
    if not r.startswith("plugin:"):
        continue
    key = r[len("plugin:"):]
    g, _, k = key.partition(".")
    desc = ((SCHEMA.get(g) or {}).get("items") or {}).get(k, {}).get("description")
    if not desc or f"「{desc}」" not in x["where"] or f"（{key}）" not in x["where"] or (ck.ADV_NOTE in x["where"]) != hidden(key):
        bad.append((x["id"], r, x["where"]))
check(len(prefs) >= 12 and not bad, f"{len(prefs)} 个本插件的配置项：都在配置说明里、中文名一字不差、写了键名，高级项（照 WebUI 另算）都带「先打开」", bad[:3])
arefs = {x["ref"] for x in every if x["ref"].startswith("astrbot:")}
check(arefs and all(r.split(":", 1)[1] in ck.ASTR and ck.ASTR[r.split(":", 1)[1]] in x["where"] for x in every for r in [x["ref"]] if r in arefs),
      f"{len(arefs)} 个 AstrBot 的设置：都写了 WebUI 位置和键名", sorted(arefs))
check(all(x["ref"] == "" or x["ref"].startswith(("plugin:", "astrbot:")) for x in every), "ref 只有 plugin:分组.键 / astrbot:键 两种写法")
check(ck.pwhere(SCHEMA, "extract.provider_id") == "本插件配置 → 从机器人说出去的话里认它答应了什么 →「抽取用哪个模型（选个便宜的）」（extract.provider_id）"
      and ck.pwhere(SCHEMA, "wake.admin_ats").endswith(ck.ADV_NOTE) and not ck.advanced(SCHEMA, "hold.enable") and ck.advanced(SCHEMA, "wake.mode"),
      "新手看得到的不带「先打开」；叫醒那组（整组挂着显示全部分组）、硬睡才用的都带", ck.pwhere(SCHEMA, "wake.admin_ats"))

print("\n[11 一项抛错 → 只有那一项变「查不了」，别的照出]")
res = ck.run_all(base(store=5))
st = [x for x in res["items"] if x["id"] == "store"]
check(st and st[0]["status"] == "skip" and "查不了" in st[0]["title"] and res["summary"]["skip"] == 1 and res["summary"]["ok"] == len(res["items"]) - 1,
      "存档那一样给坏了：存档那项变 skip（写着查不了），别的照常", st)


def boom(inp):
    raise RuntimeError("x")


def half(inp):
    return [{"id": "half", "status": "ok"}]


res = ck.run_all(base(), rules=(("a", "插件", "会出错的一项", boom), ("b", "插件", "给的不像一项", half), ("c", "插件", "版本", ck.r_version)))
check([x["status"] for x in res["items"]] == ["skip", "skip", "ok"] and res["items"][0]["id"] == "a" and "会出错的一项" in res["items"][0]["title"],
      "函数抛错 / 给的字段不全：都变 skip，后面的照跑", res["items"])
check(ck.run_all(None)["items"] and all(ck.valid(x) for x in ck.run_all(None)["items"]), "输入整个是坏的：每项都还是合法的一项（大多查不了）")

print("\n[12 to_chat：群里最多 6 条、错误在前、多的写去面板看；scope 只给全局 + 本群；没有测试号码、不靠 emoji]")
bad_inp = base(profiles=[("默认", {"admins_id": ["astrbot"], "provider_settings": {"streaming_response": True}})],
               conf=conf(wake={"mode": "hard"}, tasks={"yield_to_future_task": False}),
               models=models(extract={"configured": "", "id": "", "model": "", "exists": None}),
               platforms=[{"name": "aiocqhttp", "id": "napcat", "connected": False}], events=evs, send_fail={"offline": 1},
               sessions=[ss[0], dict(ss[1], where="群#zzzz")], yields=[{"id": "reminder", "names": ["x"]}])
res = ck.run_all(bad_inp)
probs = [x for x in res["items"] if x["status"] in ("error", "warn")]
txt = ck.to_chat(res, scope=G1, group=True)
listed = re.findall(r"^【(错误|警告)】(\d+)\.", txt, re.M)
check(len(probs) > 6 and len(listed) == 6 and [n for _, n in listed] == [str(i) for i in range(1, 7)], f"群里只列 6 条（一共 {len(probs)} 条问题）", txt)
kinds = [k for k, _ in listed]
check(kinds == sorted(kinds, key=lambda k: k != "错误") and kinds[0] == "错误", "错误在前、警告在后", kinds)
vis = [x for x in probs if x["scope"] in ("global", G1)]
check(f"还有 {len(vis) - 6} 条，去面板看" in txt, "多的写「还有 N 条，去面板看」", txt[-200:])
check("群#zzzz" not in txt and "群#efgh" not in txt, "别的群的那条（scope 是别的群）在这个群里不列", txt)
head = txt.splitlines()[0]
check(head.startswith(f"鱼力max · 说到做到 v{VER} 体检（AstrBot 4.29.4）：") and "项错误" in head and "项警告" in head, "头一行：名字、版本、AstrBot、几项错误几项警告", head)
check("只读，没改任何设置" in txt and "正常：" in txt and "  影响：" in txt and "  改：" in txt, "每条有影响、改哪；正常的一行带过；最后说只读", txt)
check(not leaks(txt) and not EMOJI.search(txt), "没有测试号码、名字，也没有 emoji", leaks(txt))
ptxt = ck.to_chat(res, scope=None, group=False)
check(len(re.findall(r"^【(?:错误|警告)】", ptxt, re.M)) == len(probs) <= ck.CHAT_PRIVATE_MAX and "群#zzzz" in ptxt and "去面板看" not in ptxt,
      "私聊（AstrBot 管理员，全部 scope）：问题全列，别的群的那条也看得到", ptxt[:300])
extra = [ck.here_item("群#abcd", "配置「只在这些群管」里没有这个群", SCHEMA)]
base_res = ck.run_all(base())
here_txt = ck.to_chat(base_res, scope=G1, group=True, extra=extra)
check("不归说到做到管" in here_txt and "【警告】1." in here_txt and "不归说到做到管" not in ck.to_chat(base_res, scope="group:群#efgh", group=True),
      "补的那一条（这个群不归它管）只在这个群里出", here_txt)
check(ck.here_item("群#abcd", "x", SCHEMA)["scope"] == G1 and ck.here_item("群#abcd", "x", SCHEMA)["ref"] == "plugin:basic.groups", "补的那一条：scope 是这个群、指向「只在这些群管」")

print("\n[13 to_log：只有问题行 + 一行汇总；head_line]")
lines = ck.to_log(res)
check(len(lines) == len(probs) + 1 and all(lv in ("error", "warn") and k for lv, k, _ in lines[:-1]) and lines[-1][0] == "info" and lines[-1][1] is None,
      f"问题 {len(probs)} 行 + 汇总 1 行（错误打警告级，汇总每次都写）", [x[2][:40] for x in lines])
oks = [x["title"] for x in res["items"] if x["status"] == "ok"]
check(not any(t in text for _, _, text in lines for t in oks) and "/说到做到 体检" in lines[-1][2] and lines[0][0] == "error", "正常的一条都不写；错误排最前；汇总里写怎么看明细",
      lines[-1])
check(not leaks(json.dumps(lines, ensure_ascii=False)) and len(ck.to_log(ck.run_all(base()))) == 1, "日志里没有测试号码；全过时只有一行汇总")
hl = ck.head_line(res, G1)
check(re.fullmatch(r"体检：\d+ 项错误、\d+ 项警告（发 /说到做到 体检 看）", hl), "「/说到做到」第一行：几项错误、几项警告（发 /说到做到 体检 看）", hl)
check(ck.head_line(ck.run_all(base())) == "体检：全部正常" and ck.head_line({"items": []}) == "体检：全部正常", "没有问题：体检：全部正常")

print("\n[14 「哪里不对」表：症状 → 先看什么 → 改哪项（README 常见问题同一份）]")
rows = ck.faq_rows(SCHEMA)
check(len(rows) == len(ck.FAQ) >= 8 and all(r["symptom"] and r["look"] and r["fix"] for r in rows), f"{len(rows)} 条，每条有症状、先看什么、改哪项")
bad = []
for r in rows:
    for f in r["fix"]:
        ref = f["ref"]
        if ref.startswith("plugin:"):
            key = ref[len("plugin:"):]
            g, _, k = key.partition(".")
            desc = ((SCHEMA.get(g) or {}).get("items") or {}).get(k, {}).get("description")
            if not desc or f["name"] != desc or f"「{desc}」" not in f["where"] or (ck.ADV_NOTE in f["where"]) != hidden(key) or not f["how"]:
                bad.append((r["id"], ref))
        elif not (ref.startswith("astrbot:") and ref.split(":", 1)[1] in ck.ASTR and f["name"] and ref.split(":", 1)[1] in f["where"]):
            bad.append((r["id"], ref))
check(not bad, "改哪项都是真的配置中文名（一字不差）；指向高级项的都写了「先打开「显示高级项」」；AstrBot 的写了位置和键名", bad)
check(set(ck.faq_refs()) == {f["ref"] for r in rows for f in r["fix"]}, "faq_refs 跟表对得上")
check(not leaks(json.dumps(rows, ensure_ascii=False)) and not re.search(r"\d{6,}", json.dumps(rows, ensure_ascii=False)), "表里没有号码")

print("\n[15 README 用的两张 Markdown 表（11-27 文档阶段）：faq_md() 跟「哪里不对」、yields.md() 跟让路表是同一份]")
check(ck.FAQ[0]["id"] == "no_effect" and ck.FAQ[0]["symptom"].startswith("装了没反应") and len({e["id"] for e in ck.FAQ}) == len(ck.FAQ),
      "「哪里不对」第一条固定「装了没反应」（统一做法六.1），编号不重复", [e["id"] for e in ck.FAQ])
md = ck.faq_md(SCHEMA)
ml = md.splitlines()
cells = [x.strip("|").split(" | ") for x in ml[2:]]
check(ml[:2] == ["| 症状 | 先看什么 | 改哪项 |", "|---|---|---|"] and len(ml) == len(ck.FAQ) + 3 and all(len(c) == 3 for c in cells),
      f"表头 + {len(ck.FAQ)} 条 + 最后一行；每行正好三格（格子里没有竖线、没有换行）", ml[:3])
check(ml[2].startswith("| 装了没反应") and cells[-1][0].strip() == ck.FAQ_LAST[0] and "体检" in ml[-1], "第一行「装了没反应」，最后一行固定指向体检", ml[-1])
check(all(r["symptom"] in md and r["look"] in md for r in rows), "每一条的症状、先看什么都在表里（跟面板一字不差）")
bad = []
for r in rows:
    for f in r["fix"]:
        piece = ck.faq_fix_md(SCHEMA, f)
        if piece not in md:
            bad.append((r["id"], f["ref"], "不在表里"))
        if f["ref"].startswith("plugin:"):
            key = f["ref"][len("plugin:"):]
            if not piece.startswith(f"本插件配置「{f['name']}」") or (ck.ADV_NOTE in piece) != hidden(key):
                bad.append((r["id"], f["ref"], piece))
        elif f["ref"].split(":", 1)[1] not in piece:
            bad.append((r["id"], f["ref"], piece))
check(not bad, "改哪项：本插件的写「本插件配置「中文名」」、高级项带「（先打开「显示高级项」）」；AstrBot 的写位置和键名；后面「→ 怎么改」", bad[:3])
check(not leaks(md) and not re.search(r"\d{6,}", md), "表里没有号码、名字")
ym = yd.md()
yl = ym.splitlines()
ycells = [x.strip("|").split(" | ") for x in yl[2:]]
check(yl[:2] == ["| 插件 / AstrBot 功能 | 一起装会怎样 | 为什么 | 去哪关 / 要不要改 |", "|---|---|---|---|"] and len(yl) == len(yd.YIELDS) + 2
      and all(len(c) == 4 for c in ycells), f"让路表：表头 + {len(yd.YIELDS)} 行，每行四格（跟面板「让路表」的列一样）", yl[:3])
check(all(ycells[i][0].strip() == e["label"] and e["we"] in ycells[i][1] and ycells[i][2].strip() == e["why"] and e["their"] in ycells[i][3]
          for i, e in enumerate(yd.YIELDS)), "每一行就是让路表的那一条：名字、我们怎么做、为什么、去它哪项关（顺序也一样）")
check(all(e["absent"] in ym for e in yd.family()) and "AstrBot 4.30 上不一样" in ycells[[e["id"] for e in yd.YIELDS].index("conversa")][1]
      and "这一版 AstrBot（4.30）" not in ym,
      "兄弟插件写了没装时怎样；Conversa 那行两个版本的情况都写了（README 里不说「这一版」）")
check(yd.BY_ID.get("catchup", {}).get("star") == "astrbot_plugin_fatfish_catchup" and "补回" in yd.BY_ID["catchup"]["we"]
      and "0.6.0" in yd.BY_ID["alive"]["we"] and "先问本插件" in yd.BY_ID["alive"]["we"],
      "兄弟插件补上掉线补回（补回之前先问它在不在）；活人感那条写明 0.6.0 起冷场 / 收尾之前也先问")
check(not leaks(ym) and not re.search(r"\d{6,}", ym) and "http" not in ym, "让路表里没有号码、名字、链接")

ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
