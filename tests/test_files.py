#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文件和规矩的检查（不用装 AstrBot）：python tests/test_files.py [插件目录 默认上一层]
配置说明和代码里的默认值对得上、每项都有说明和提示；配置分层（新手默认只看见 5 项、‼️ 两处、hint ≤ 120 字、老键一个不少；
  v0.3.0 照统一做法十.3：「开启」收进高级项、最外层「还要调别的」下拉框 show_section、价格三项 invisible）；
metadata / LICENSE / CHANGELOG（版本号从 metadata.yaml 读，三处一致，不写死：统一做法六.5；十.5 只留最近 3 版）、i18n 四个文件、.gitattributes、CI；
README 照十.5 瘦身（第一屏、3 步上手、常见问题、常用配置、反馈；「常见问题」跟 core/checkup.faq_md 逐字一样），别的挪到 docs/详细说明.md
  （章节顺序、锚点、「和别的插件一起装」那张表跟 core/yields.md 逐字一样、配置全表）；
Python 3.10 能跑；core/ 不 import AstrBot；钩子都兜着异常（不数个数）、停事件 / 清结果之前先替天使之心收口、不改系统提示；
（第 4 批）入口闸门 + 收尾 handler 的优先级、钩子开头问 hook_allows、会话开关走 fishkit（不再靠 SessionServiceManager）；
（第 8 批）core/ 也不 import fishkit；平台加载后再体检一遍的钩子、面板 doctor 接口在；
文件里没有像 QQ 号 / 群号那样的长数字、没有外部链接（隐私）；
兼容检测清单（promise-17）：用到的 AstrBot 内部模块 / 属性，装了 AstrBot 就在子进程里逐个 import（临时目录当 ASTRBOT_ROOT），
这一版有没有、没有走哪条路（只打提示，不算失败）。"""

import ast
import importlib.util
import json
import re
import sys
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
from core import hold as hd  # noqa: E402
from core import table as tb  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:800]}"))


schema = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
main_src = (d / "main.py").read_text(encoding="utf-8")

print("[1 配置]")
ADV = "show_advanced"  # 「显示高级项」开关（最外层一个、组里各一个）：不是配置分组、代码也不读它（只管 WebUI 里收不收起来）
SEC = "show_section"  # （v0.3.0，十.3）最外层「还要调别的」下拉框：也只管 WebUI 里显示哪一组
UI = (ADV, SEC)
check([g for g in schema if g not in UI] == ["basic", "extract", "tasks", "hold", "wake"], "五组：总开关 / 认它答应了什么 / 到点的事 / 说了去睡 / 叫醒", list(schema))
bad = []
for g, v in schema.items():
    if g in UI:
        continue  # 最外层的「还要调别的」、老的「显示全部分组」开关（[1b] 单独查）
    if not v.get("description") or v.get("type") != "object":
        bad.append(g)
    for k, s in (v.get("items") or {}).items():
        if not s.get("description") or not s.get("hint") or s.get("type") not in ("bool", "int", "float", "string", "list", "text"):
            bad.append(f"{g}.{k}")
        dv = s.get("default")
        want = {"bool": bool, "int": int, "float": (int, float), "string": str, "list": list, "text": str}.get(s.get("type"))
        if want and (not isinstance(dv, want) or (s.get("type") == "int" and isinstance(dv, bool))):
            bad.append(f"{g}.{k} 默认值类型")
        if "options" in s and dv not in s["options"]:
            bad.append(f"{g}.{k} 默认值不在选项里")
check(not bad, "每一项都有 description 和 hint、默认值类型对", bad)
T, Hd = schema["tasks"]["items"], schema["hold"]["items"]
check(all(T[k]["default"] == tb.DEFAULTS[k] for k in ("max_pending", "max_daily", "admin_unlimited", "grace_min")), "到点的事：配置默认值 = 代码默认值")
check(all(Hd[k]["default"] == hd.DEFAULTS[k] for k in Hd if k != ADV), "约束：配置默认值 = 代码默认值",
      {k: (Hd[k]["default"], hd.DEFAULTS.get(k)) for k in Hd if k != ADV})
W = schema["wake"]["items"]
check(all(W[k]["default"] == hd.DEFAULTS["wake_" + k] for k in W if k != ADV), "叫醒：配置默认值 = 代码默认值")
runner_src = (d / "modules" / "runner.py").read_text(encoding="utf-8")
used = set(re.findall(r'(?:self|h)\.c\("(\w+)", "(\w+)"', main_src + runner_src))
used |= {("hold", k) for k in re.findall(r'\bh\("(\w+)"', main_src)} | {("wake", k) for k in re.findall(r'\bw\("(\w+)"', main_src)}
declared = {(g, k) for g, v in schema.items() if g not in UI for k in v["items"] if k != ADV}
check(used == declared, "代码里读的配置项 = 配置说明里写的（不多不少）", (used ^ declared))
lits = re.findall(r'(?:self|h)\.c\("(\w+)", "(\w+)", ("[^"]*"|True|False|\d+|\[\])\)', main_src + runner_src)
mism = [(g, k, lit) for g, k, lit in lits if json.dumps(schema[g]["items"][k]["default"]) != {"True": "true", "False": "false"}.get(lit, lit)]
check(not mism, "代码里写的默认值 = 配置说明的默认值", mism)
check(schema["tasks"]["items"]["fallback"]["default"] is True and schema["tasks"]["items"]["group_via"]["default"] == "at",
      "主动发的消息最克制：群里在原地 @，模型叫不通才发系统提示（能关）")
wm = W.get("mode") or {}
check(wm.get("default") == "soft" and wm.get("options") == ["soft", "hard"] and len(wm.get("labels") or []) == 2
      and "谁找都不回" in wm.get("hint", "") and "有人找就醒" in wm.get("hint", "") and wm.get("labels") == ["有人找就醒", "谁找都不回"],
      "（v0.1.1）叫醒那一档：默认 soft（有人找就醒），hard 是可选的（v0.3.0 起叫「谁找都不回」，以前叫「硬睡」），说明里两档都写了", wm)
check(hd.DEFAULTS.get("wake_mode") == "soft" and hasattr(hd.Holds, "soft") and hd.Holds({}).soft() and not hd.Holds({}, conf={"wake_mode": "hard"}).soft(),
      "（v0.1.1）代码里的默认也是有人找就醒；填 hard 才是硬睡")

print("\n[1b 配置分层：新手只看见几项，其余收进高级（鱼力max 统一做法二.2、二.4）]")
# v0.1.2 的 31 个老键（只增不减：不改名、不挪组、不换类型 —— 不然老用户这一项的值会丢）
OLD_KEYS = {
    "basic": {"enabled": "bool", "groups": "list", "private": "bool", "tz": "string"},
    "extract": {"provider_id": "string", "timeout_sec": "int"},
    "tasks": {"enable": "bool", "max_pending": "int", "max_daily": "int", "admin_unlimited": "bool", "grace_min": "int",
              "group_via": "string", "speak_provider_id": "string", "fallback": "bool", "promise_enable": "bool"},
    "hold": {"enable": "bool", "sleep_nap_min": "int", "night_from": "int", "wake_hour": "int", "away_min": "int", "lurk_min": "int",
             "quiet_min": "int", "ignore_min": "int", "nosticker_min": "int", "stated_max_min": "int"},
    "wake": {"mode": "string", "admin_ats": "int", "people": "int", "window_min": "int", "private_msgs": "int", "floor_min": "int"},
}
COMMON = ["basic.groups", "basic.private", "extract.provider_id", "tasks.enable", "hold.enable"]  # 十.3：「开启」收进了高级项
MISSING = object()
TYPE_DEFAULT = {"bool": False, "int": 0, "float": 0.0, "string": "", "text": "", "list": [], "object": {}}  # 跟 AstrBot 的 DEFAULT_VALUE_MAP 一样


def default_of(items, key):
    """condition 比的那个键（同一层；「键.子键」顺着往下）的默认值；没写 default 按类型补（AstrBot 也这样）"""
    cur, parts = items, str(key).split(".")
    for i, part in enumerate(parts):
        node = cur.get(part) if isinstance(cur, dict) else None
        if not isinstance(node, dict):
            return MISSING
        if i == len(parts) - 1:
            return node["default"] if "default" in node else TYPE_DEFAULT.get(node.get("type"), MISSING)
        cur = node.get("items") or {}
    return MISSING


def same(a, b):
    """照 WebUI 的 !== 比：true 不等于 1，也不等于 "true"""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return type(a) is type(b) and a == b


nodes, cond_bad = [], []  # nodes：(路径, 配置项, 新手默认看不看得到, 挂没挂在「显示高级项」下面)


def walk(items, path, visible, adv):
    for k, v in items.items():
        p, vis, a = path + k, visible and not v.get("invisible"), adv
        for ck_, cv in (v.get("condition") or {}).items():
            dv = default_of(items, ck_)
            if dv is MISSING:
                cond_bad.append(f"{p}：condition 里的「{ck_}」不在同一层")
                vis = False
            elif not same(dv, cv):
                vis = False
            a = a or ck_.split(".")[0] in UI
        nodes.append((p, v, vis, a))
        if v.get("type") == "object":
            walk(v.get("items") or {}, p + ".", vis, a)


walk(schema, "", True, False)
leaves = [(p, v, vis, a) for p, v, vis, a in nodes if v.get("type") != "object" and p.rsplit(".", 1)[-1] not in UI]
shown = [p for p, v, vis, a in leaves if vis]
check(not cond_bad, "condition 里比的键都在同一层（AstrBot 只在同一层找，找不到就永远不显示）", cond_bad)
check(shown == COMMON and len(shown) <= 8, f"新手默认只看得到 {len(shown)} 项（≤ 8，不算「显示高级项」「还要调别的」）：只在这些群、私聊、认它答应了什么的模型、两块的开关", shown)
odd = [p for p, v, vis, a in leaves if not vis and not a]
check(not odd, "每一项都归了类：要么默认就看得到（常用），要么挂在「显示高级项」/「还要调别的」下面（高级）", odd)
ss = schema.get(SEC) or {}
top = list(schema)
check(ss.get("type") == "string" and ss.get("default") == "none" and ss.get("options") == ["none", "wake"] and (ss.get("labels") or [])[:1] == ["不调"]
      and len(ss.get("labels") or []) == 2 and ss.get("labels")[1].startswith("叫醒") and ss.get("description") == "还要调别的"
      and ss.get("hint", "").startswith("选哪块就只显示哪块；不调 = 收起来，改过的照样生效。")
      and top.index(SEC) == top.index("hold") + 1 and top.index(ADV) == top.index(SEC) + 1 and top.index("wake") == top.index(ADV) + 1,
      "（十.3）最外层「还要调别的」下拉框 show_section：string、默认 none、选项 不调 / 叫醒，放在「说了去睡」那组和「叫醒」那组之间", ss)
check(schema["wake"].get("condition") == {SEC: "wake"} and "collapsed" not in schema["wake"]
      and schema[ADV].get("invisible") is True and schema[ADV].get("type") == "bool" and schema[ADV].get("default") is False,
      "「叫醒」整组挂 show_section=wake（选了就直接摊开，去掉 collapsed）；老的「显示全部分组」留着键、invisible", (schema["wake"].get("condition"), schema[ADV]))
check(all(ADV in schema[g]["items"] and schema[g]["items"][ADV].get("description") == "显示高级项" for g in ("basic", "extract", "tasks", "hold"))
      and ADV not in schema["wake"]["items"], "另外四组各有一个组里的开关，改名「显示高级项」（键还是 show_advanced）")
sa = [v for p, v, vis, a in nodes if p.rsplit(".", 1)[-1] == ADV]
check(len(sa) == 5 and all(v.get("type") == "bool" and v.get("default") is False and "关着只是收起来" in v.get("hint", "") for v in sa),
      "5 个「显示高级项」（四组各一个 + 老的最外层那个）都是开关、默认关，说明写着「关着只是收起来」（改过的照样生效）")
en_ = schema["basic"]["items"]["enabled"]
check(en_.get("condition") == {ADV: True} and not en_.get("obvious_hint") and "停用" in en_.get("hint", "") and list(schema["basic"]["items"])[0] == "enabled",
      "（十.3）「开启 鱼力max · 说到做到」收进「总开关和范围」的高级项（位置不动），说明写着也可以在插件列表里停用", en_)
inv = sorted(p for p, v, vis, a in nodes if v.get("invisible"))
check(inv == ["basic.price_hit", "basic.price_miss", "basic.price_out", ADV],
      "（十.3）不在配置页显示的：价格三项、老的「显示全部分组」（键留着、值照样生效）；时区那一项没藏（老用户升级前清空过的要靠它改）", inv)
check(all("100" in schema[g]["items"][k]["hint"] and "没另选模型时" in schema[g]["items"][k]["hint"]
          for g, k in (("extract", "daily_max"), ("tasks", "speak_daily_max"), ("extract", "provider_id"))),
      "「没另选模型时最多 100 次 / 句」写在说明里（十一.7：藏着的规则写明）")
hard = {k: W[k].get("condition") for k in ("admin_ats", "people", "window_min", "private_msgs")}
check(all(c == {"mode": "hard"} for c in hard.values()) and "condition" not in W["mode"] and "condition" not in W["floor_min"],
      "只在硬睡档用的 4 项挂在「硬睡」下面（默认档看不到）；两档都用的照常显示", hard)
obv = [p for p, v, vis, a in nodes if vis and v.get("obvious_hint")]
check(obv == ["basic", "extract.provider_id"] and len(obv) <= 3, "‼️ 只有两处：总开关那组的「第一次用」、抽取模型（最该选的一项）", obv)
check(all(v.get("hint") for p, v, vis, a in nodes if v.get("obvious_hint")), "写了 obvious_hint 的都配着 hint（不然 WebUI 不显示 ‼️）")
ph = schema["extract"]["items"]["provider_id"]
check(ph["hint"].startswith("最该选的一项：") and "留空" in ph["hint"] and "对话模型" in ph["hint"] and "贵" in ph["hint"]
      and "便宜" in ph["description"] and ph.get("_special") == "select_provider" and ph["description"].startswith("认它答应了什么"),
      "认它答应了什么的模型：hint 开头「最该选的一项」、写明留空 = 用对话模型（往往最贵）；描述带「选个便宜的」", ph)
check(schema["basic"].get("obvious_hint") and "第一次用" in schema["basic"].get("hint", "") and "体检" in schema["basic"]["hint"],
      "「第一次用」写在第一组的说明里（不用假字段）", schema["basic"].get("hint"))
long_hints = [(p, len(v.get("hint") or "")) for p, v, vis, a in nodes if len(v.get("hint") or "") > 80]
check(not long_hints, "（十一.7）每条 hint ≤ 80 字（超过的拆短；细节、原理写 docs）", long_hints)
coined = [p for p, v, vis, a in nodes for t in [v.get("description"), v.get("hint")] + list(v.get("labels") or []) + list(v.get("subtitles") or [])
          if t and ("硬睡" in str(t) or "没改过就按" in str(t))]
check(not coined, "（十.4 / 十一.7）配置页不写自造词「硬睡」（叫「谁找都不回」）、不写藏着的规则「没改过就按 100 算」（写「没另选模型时最多 100 次」）", coined)
check("硬睡" not in schema["basic"]["items"]["private"]["hint"] and "叫醒" not in schema["basic"]["items"]["private"]["hint"]
      and "定时任务" not in schema["tasks"]["items"]["enable"]["hint"] and "30 分钟" not in schema["tasks"]["items"]["promise_enable"]["hint"],
      "（调研说到做到第 4 条）「私聊里也管」不再引用「叫醒」组；「开启到点的事」不再讲让给 AstrBot 定时任务（只留在那一项）；「没说时间的答应」不写 30 分钟 / 90 分钟 / 3 次 / 3 天")
VER = re.compile(r"(?i)\d+\.\d+\.\d+|v\d+(?:\.\d+)+")  # 「0.1.1」「v0.3」（不用 \b：中文紧挨着时没有词边界）
vers = [p for p, v, vis, a in nodes for t in [v.get("description"), v.get("hint")] + list(v.get("labels") or []) + list(v.get("subtitles") or [])
        if t and VER.search(str(t))]
check(not vers, "描述、说明、选项名里不写版本号", vers)
check(not [p for p, v, vis, a in nodes if any(str(k).startswith("_readonly") for k in v)], "不用 _readonly 这类前端不认的假字段")
lost = [f"{g}.{k}" for g, ks in OLD_KEYS.items() for k, t in ks.items() if (schema.get(g, {}).get("items") or {}).get(k, {}).get("type") != t]
check(sum(len(x) for x in OLD_KEYS.values()) == 31 and not lost, "v0.1.2 的 31 个老键一个不少：没改名、没挪组、没换类型", lost)
wmo = W["mode"]
check(len(wmo.get("subtitles") or []) == len(wmo["options"]) and all(len(x) <= 8 for x in wmo["labels"]),
      "叫醒那一档：选项名是短名，说明放在 subtitles", wmo)
gv = schema["tasks"]["items"]["group_via"]
check(len(gv.get("subtitles") or []) == len(gv["options"]) and all(len(x) <= 8 for x in gv["labels"]), "群里答应的怎么发：选项名是短名，说明放在 subtitles", gv)
NEW = {("extract", "daily_max"): 300, ("extract", "per_conv_hour"): 30, ("tasks", "speak_daily_max"): 200}
check(all(schema[g]["items"][k]["default"] == dv and schema[g]["items"][k].get("condition") == {ADV: True} for (g, k), dv in NEW.items())
      and schema["basic"]["items"]["tz"]["default"] == "" and schema["basic"]["items"]["group_admin_rights"].get("condition") == {ADV: True},
      "花费的三个上限（抽取每天 300 / 每个对话每小时 30、到点那句每天 200）在高级里；时区默认留空 = 跟 AstrBot")
yf = schema["tasks"]["items"].get("yield_to_future_task") or {}
check(yf.get("type") == "bool" and yf.get("default") is True and yf.get("condition") == {ADV: True} and "定时任务" in yf.get("hint", "")
      and "这一轮" in yf.get("description", "") and "不调模型" in yf.get("hint", "") and "可能漏" in yf.get("hint", "") and "两边都记" in yf.get("hint", "") and "同一时间" not in yf.get("hint", "")
      and list(schema["tasks"]["items"])[-1] == "yield_to_future_task",
      "（promise-02；v0.3.0 Mario 定的）「AstrBot 的定时任务这一轮定了，这一轮就不记」：默认开、在高级里、排在到点那组最后（老键位置不动）；"
      "说明写着不调模型认、同一轮另外答应的可能漏、关掉 = 不让（两边都记，跟老版本里关掉一样）", yf)
bo = schema["hold"]["items"].get("block_others_proactive") or {}
check(bo.get("type") == "bool" and bo.get("default") is True and bo.get("condition") == {ADV: True} and hd.DEFAULTS.get("block_others_proactive") is True
      and "定时任务照发" in bo.get("hint", "") and "不算叫醒" in bo.get("hint", "") and list(schema["hold"]["items"])[-1] == "block_others_proactive",
      "（promise-01）新开关「别的插件替它主动开口也挡下」：默认开、在高级里、排在约束那组最后；说明写着 AstrBot 的定时任务照发、不算叫醒", bo)
HI = list(schema["hold"]["items"])
ins, sam = schema["hold"]["items"].get("instant") or {}, W.get("soft_awake_min") or {}
check(ins.get("type") == "bool" and ins.get("default") is True and ins.get("condition") == {ADV: True} and hd.DEFAULTS.get("instant") is True
      and "instant" in HI and HI.index("instant") == len(HI) - 2 and "认" in ins.get("hint", ""),
      "（第 6 批 promise-05）新开关「说完「我去睡了」马上就算」：默认开、在高级里、排在老键后面（约束那组倒数第二，最后一项还是上一批的）", ins)
check(sam.get("type") == "int" and sam.get("default") == 10 == hd.DEFAULTS.get("wake_soft_awake_min") and sam.get("condition") == {"mode": "soft"}
      and list(W)[-1] == "soft_awake_min" and "填 0" in sam.get("hint", "") and "接着睡" in sam.get("hint", ""),
      "（第 6 批 promise-C2）新项「被叫醒以后醒几分钟」：默认 10、只在「有人找就醒」那一档显示、排在叫醒那组最后、写明填 0 = 叫醒一次整段结束", sam)
TI = list(schema["tasks"]["items"])
NEW7 = {"min_interval_min": ("int", 30), "interval_night_skip": ("bool", True), "risk_pause_min": ("int", 120)}
bad7 = [k for k, (ty, dv) in NEW7.items()
        if (schema["tasks"]["items"].get(k) or {}).get("type") != ty or schema["tasks"]["items"][k].get("default") != dv
        or schema["tasks"]["items"][k].get("condition") != {ADV: True}]
check(not bad7 and TI[-4:] == ["min_interval_min", "interval_night_skip", "risk_pause_min", "yield_to_future_task"]
      and tb.DEFAULTS.get("min_interval_min") == 30 and tb.DEFAULTS.get("interval_night_skip") is True
      and "60 分钟" in schema["tasks"]["items"]["min_interval_min"]["hint"] and "填 0" in schema["tasks"]["items"]["risk_pause_min"]["hint"]
      and "retcode" not in schema["tasks"]["items"]["risk_pause_min"]["hint"],
      "（第 7 批 promise-04 / 09）新项：每隔多久的最短间隔（默认 30，写明群里至少 60）、夜里顺延（默认开）、风控暂停多久（默认 120，"
      "填 0 = 不暂停）—— 都在高级里、排在老键后面（到点那组最后一项还是上一批的），代码默认值一样", (bad7, TI[-4:]))
sph = schema["tasks"]["items"]["speak_provider_id"]["hint"]
check("人格跟这个对话用的一样" in sph and "默认人格" not in sph and "最近几句聊天" in sph and "预览" in schema["tasks"]["items"]["speak_daily_max"]["hint"],
      "（第 5 批 promise-03 / 16 / C7）到点那句：说明写着人格跟这个对话用的一样、带最近几句聊天；每日上限写着预览也算在里面", sph)

print("\n[2 metadata / LICENSE / CHANGELOG（鱼力max 统一做法六.2、七）：版本号只写在 metadata / main.py / CHANGELOG 三处，这里从 metadata 读、不写死]")
meta, lists, key = {}, {}, None
for line in (d / "metadata.yaml").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(\w+):\s*(.*)$", line)
    if m:
        key = m.group(1)
        meta[key] = m.group(2).strip().strip('"')
        continue
    m = re.match(r"^\s+-\s+(.+)$", line)
    if m and key:
        lists.setdefault(key, []).append(m.group(1).strip().strip('"'))
tags, plats = lists.get("tags", []), lists.get("support_platforms", [])
VER = meta.get("version", "")
VER_IN_TEXT = re.compile(r"(?i)\bv?\d+\.\d+\.\d+|v\d+\.\d+")  # 「0.1.1」「v0.3」
check(meta.get("name") == "astrbot_plugin_fatfish_promise", "name")
check(meta.get("display_name") == "鱼力max · 说到做到", "display_name")
desc = meta.get("desc", "")
first = desc.split("。")[0]
check(len(first) <= 40 and "一起装" in desc and "让路" not in desc and "AstrBot 自带的定时任务" in desc and "细节和配置见 README" not in desc
      and not VER_IN_TEXT.search(desc),
      f"desc：第一句讲效果（{len(first)} 字，≤ 40）、写了跟 AstrBot 定时任务 / 鱼力max 其他插件一起装（不用「让路」这个词）、不写「细节和配置见 README」、不写版本号", desc)
sd = meta.get("short_desc", "")
check(0 < len(sd) <= 30 and not VER_IN_TEXT.search(sd), f"short_desc {len(sd)} 字（≤ 30），不写版本号", sd)
check(re.fullmatch(r"v\d+\.\d+\.\d+", VER) and meta.get("author") == "Vegra85" and meta.get("license") == "MIT", "版本号写成 vX.Y.Z / 作者 / 许可", VER)
mv = re.search(r'^VERSION\s*=\s*"([^"]+)"', main_src, re.M)
check(mv and mv.group(1) == VER.lstrip("v") and not mv.group(1).startswith("v"), "main.py 的 VERSION = metadata 的版本号（不带 v：日志、体检、面板自己加）",
      mv.group(1) if mv else None)
check(meta.get("repo") == "https://github.com/Vegra85/astrbot_plugin_fatfish_promise" and meta.get("social_link") == "https://github.com/Vegra85", "repo / social_link")
check(meta.get("category") == "productivity" and meta.get("astrbot_version") == ">=4.29,<5",
      "category 是分类 ID productivity（4.30 的市场只认 ID）；AstrBot 版本范围不收紧（>=4.29,<5）", (meta.get("category"), meta.get("astrbot_version")))
check(plats == ["aiocqhttp"] and 3 <= len(tags) <= 6 and tags[:1] == ["鱼力max"] and {"大肥鱼", "DeepSeek"} <= set(tags)
      and not {"插件", "AI", "ai"} & set(tags),
      "只支持 aiocqhttp；tags 3～6 个、第一个是鱼力max，留着大肥鱼、DeepSeek（11-27 定），不写「插件」「AI」这种空词", (plats, tags))
check("views" not in meta and "pages" not in meta, "metadata 里不声明 views / pages（页面靠 views/panel 自动发现）")
check("Copyright (c) 2026 Vegra85" in (d / "LICENSE").read_text(encoding="utf-8"), "LICENSE：MIT，2026 Vegra85")
cl = (d / "CHANGELOG.md").read_text(encoding="utf-8")
heads = re.findall(r"(?m)^## (v\d+\.\d+\.\d+)（(\d{4}-\d{2}-\d{2})）$", cl)
check(cl.startswith("# 更新日志\n\n## ") and heads and heads[0][0] == VER, f"CHANGELOG 最上面一节就是 metadata 的这一版（{VER}）", heads[:2])
top = cl.split("\n## ")[1] if "\n## " in cl else ""
# （11-29 v0.2.1）小版本那节可以没有「修了」（只挪了盐）：有「修了」才要差距清单编号
check("一句话：" in top and "**升级须知**" in top and top.find("**升级须知**") < top.find("- **")
      and ("**修了**" not in top or "（promise-" in top) and "{{" not in cl,
      "这一版那节：一句话、升级须知在最前、有「修了」就带差距清单编号、没有没填的占位符")
check(len(heads) == len(set(h[0] for h in heads)) and len(heads) <= 3
      and cl.rstrip().splitlines()[-1].endswith("https://github.com/Vegra85/astrbot_plugin_fatfish_promise/blob/main/docs/CHANGELOG_更早.md"),
      f"（十.5）CHANGELOG 只留最近 3 个版本（{len(heads)} 个），末尾一行完整地址指向 docs/CHANGELOG_更早.md", heads)
older = (d / "docs" / "CHANGELOG_更早.md").read_text(encoding="utf-8") if (d / "docs" / "CHANGELOG_更早.md").is_file() else ""
oheads = re.findall(r"(?m)^## (v\d+\.\d+\.\d+)（(\d{4}-\d{2}-\d{2})）$", older)
check(("v0.1.0", "2026-11-08") in oheads and not {h[0] for h in heads} & {h[0] for h in oheads} and not re.search(r"\d{6,}", older),
      "更早的版本（v0.1.0 起）都在 docs/CHANGELOG_更早.md，跟 CHANGELOG 不重复、没有长数字", oheads)
if top.startswith("v0.3"):
    u0 = top.find("**升级须知**")
    u1 = top.find("\n\n- **", top.find("\n\n- **", u0) + 1)  # 升级须知那一段（到第二个空行前：后面是这一版的各块）
    up = top[u0:u1] if u0 >= 0 and u1 > u0 else top
    check(all(w in up for w in ("面板改版", "「体检」「花费」「哪里不对」三个页签没了", "体检明细", "花了多少", "还要调别的", "显示高级项", "价格",
                                "不在配置页显示", "同一轮里它嘴上另外答应的第二件事可能漏", "定时任务")),
          "v0.3.0 的升级须知写清（十.8）：默认行为变了（这一轮交给 AstrBot、第二件事可能漏）、面板改版（三个页签没了、在哪看）、"
          "「显示全部分组」换成「还要调别的」、「开启」收进高级项、哪些项不在配置页显示了", up[:300])
check(not (d / "requirements.txt").exists(), "不要第三方库（没有 requirements.txt）")

print("\n[2b i18n（统一做法四.1、六.3）：zh-CN / en-US，外加只写面板标题的 ja-JP / ru-RU]")
idir = d / ".astrbot-plugin" / "i18n"
loc = {}
for name in ("zh-CN", "en-US", "ja-JP", "ru-RU"):
    try:
        loc[name] = json.loads((idir / f"{name}.json").read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        loc[name] = e
check(all(isinstance(v, dict) for v in loc.values()), "四个语言文件都在、都是合法的 JSON 对象", {k: repr(v)[:80] for k, v in loc.items() if not isinstance(v, dict)})
ok_loc = {k: v for k, v in loc.items() if isinstance(v, dict)}


def dotted(o):
    return [k for k, v in o.items() if "." in str(k)] + [x for v in o.values() if isinstance(v, dict) for x in dotted(v)] if isinstance(o, dict) else []


check(not [k for v in ok_loc.values() for k in dotted(v)], "没有带点号的键（AstrBot 只认嵌套写法）")
check(all(((v.get(p) or {}).get("panel") or {}).get("title") for v in ok_loc.values() for p in ("views", "pages")) and len(ok_loc) == 4,
      "四个文件都写了 views.panel.title 和 pages.panel.title（4.29.4 的插件卡片读 pages.，4.30 先读 views.；不写就显示成「panel」）")
zh, en = ok_loc.get("zh-CN") or {}, ok_loc.get("en-US") or {}
check("config" not in zh and set(zh) == {"views", "pages"}, "zh-CN 只写面板标题（配置的中文以 _conf_schema.json 为准，不重复写）", list(zh))
em = en.get("metadata") or {}
check(all(str(em.get(k) or "").strip() for k in ("display_name", "short_desc", "desc")) and em.get("display_name", "").startswith("FatFish · "),
      "en-US 写了 metadata 的三项（FatFish · …）", em)
ATTRS = {"description", "hint", "labels", "subtitles"}


def unknown(o, items, path=""):
    out = []
    for k, v in (o or {}).items():
        if k in ATTRS:
            continue
        node = items.get(k) if isinstance(items, dict) else None
        if not isinstance(node, dict):
            out.append(path + k)
        elif isinstance(v, dict) and node.get("type") == "object":
            out += unknown(v, node.get("items") or {}, path + k + ".")
    return out


ec = en.get("config") or {}
check(not unknown(ec, schema), "en-US 的 config 里的键在 _conf_schema.json 里都有（改了键名忘了改翻译会报出来）", unknown(ec, schema))


def en_node(path):
    cur = ec
    for part in path.split("."):
        cur = (cur or {}).get(part) if isinstance(cur, dict) else None
    return cur if isinstance(cur, dict) else {}


need = COMMON + [p for p, v, vis, a in nodes if p.rsplit(".", 1)[-1] in UI]
check(all(en_node(p).get("description") for p in need) and all(en_node(g).get("description") for g in ("basic", "extract", "tasks", "hold")),
      f"en-US 翻了新手默认看得到的 {len(COMMON)} 项、{len(need) - len(COMMON)} 个「显示高级项」/「还要调别的」和看得到的四个分组（高级项先不翻）",
      [p for p in need if not en_node(p).get("description")])
ga = (d / ".gitattributes").read_text(encoding="utf-8") if (d / ".gitattributes").is_file() else ""
check(all(re.search(rf"(?m)^{re.escape(x)}\s+export-ignore\s*$", ga) for x in ("tests/", ".github/", "docs/")) and "* text=auto" in ga,
      ".gitattributes：tests/、.github/、docs/ 不进市场下载包（原来的 text=auto 留着）", ga)
ci = (d / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8") if (d / ".github" / "workflows" / "test.yml").is_file() else ""
check(ci.startswith("# 鱼力max 插件统一 CI") and all(re.search(rf"(?m)^  {j}:$", ci) for j in ("contract", "unit", "e2e", "family")),
      ".github/workflows/test.yml 是鱼力max 统一的那份（契约检查、单测、e2e、family 四个任务）")

print("\n[3 README（统一做法六.1、十.5）：第一屏 一句话 → 效果对比 → 单装提示 → 3 步上手 → 常见问题 → 常用配置 → 反馈；别的在 docs/详细说明.md]")
from core import checkup as ck  # noqa: E402
from core import yields as yd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import readme_tables as rt  # noqa: E402

FK = rt.mount_where(ck, d)  # （v0.3.0）README「常见问题」那张表的「去哪改」用 fishkit 1.3.0 的位置表（跟 main.py 导入时挂的一样）

rd = (d / "README.md").read_text(encoding="utf-8")
rl = rd.splitlines()
DOC = (d / "docs" / "详细说明.md").read_text(encoding="utf-8") if (d / "docs" / "详细说明.md").is_file() else ""
REPO = "https://github.com/Vegra85/astrbot_plugin_fatfish_promise"


def sections(text):
    """README → [(二级标题, 这一节的字)]（只认「## 」开头的）"""
    out, cur, buf = [], None, []
    for ln in text.splitlines():
        if ln.startswith("## "):
            if cur is not None:
                out.append((cur, "\n".join(buf)))
            cur, buf = ln[3:].strip(), []
        elif cur is not None:
            buf.append(ln)
    if cur is not None:
        out.append((cur, "\n".join(buf)))
    return out


SECS = sections(rd)
TITLES = [t for t, _ in SECS]
DSECS = sections(DOC)
DTITLES = [t for t, _ in DSECS]


def sec(prefix):
    return next((body for t, body in SECS if t.startswith(prefix)), "")


def dsec(prefix):
    return next((body for t, body in DSECS if t.startswith(prefix)), "")


check(rd.startswith("# 鱼力max · 说到做到\n\n**"), "标题，下面第一行就是加粗的一句话")
one = re.match(r"\*\*(.+?)\*\*$", rl[2] if len(rl) > 2 else "")
check(one and len(one.group(1)) <= 40, f"一句话：装了以后群里会发生什么（{len(one.group(1)) if one else '?'} 字，≤ 40）", rl[2:3])
lead = rd[: rd.find("\n## ")]
check("| 没装 | 装了 |" in lead and len([x for x in lead.splitlines() if x.startswith("| ")]) >= 4, "一句话下面是「没装 / 装了」对比表（三行）")
check("现在没有会让它主动开口的东西" in lead and "「我去睡了」这一套基本看不出变化" in lead and "AstrBot 自带的定时任务" in lead and "不会提醒两次" in lead,
      "第一屏写明（十.4、十.7）：单独装时「我去睡了」看不出变化（跟体检那条提示同一句话）、跟 AstrBot 自带的定时任务一起用不会提醒两次", lead[-400:])
check(TITLES == ["3 步上手", "常见问题（症状 → 先看什么 → 改哪项）", "常用配置", "反馈"],
      "（十.5）README 只有四节：3 步上手、常见问题、常用配置、反馈（AstrBot 的插件详情页会把 README 全文显示出来）", TITLES)
check(len(rl) <= 80, f"README {len(rl)} 行（≤ 80：以前 300 多行）")
screen = rd[: rd.find('<a id="config"></a>')]  # 第一屏：开头到「常见问题」为止
check(not VER_IN_TEXT.search(screen) and "试用版" not in screen and "九颗" not in screen and "系列" not in screen,
      "第一屏不写版本号、「试用版」、系列介绍（系列挪到 docs）", VER_IN_TEXT.findall(screen))
st = sec("3 步上手")
check(all(f"{i}. **{w}**" in st for i, w in ((1, "装"), (2, "填"), (3, "体检"))) and "/说到做到 体检" in st
      and f"「{schema['extract']['items']['provider_id']['description']}」" in st and "显示高级项" in st and "还要调别的" in st and "提示" in st,
      "3 步上手：装 → 填（选个便宜的模型，写配置里的原名）→ 发「/说到做到 体检」；其余收在「显示高级项」「还要调别的」里")
faq = sec("常见问题")
check(ck.faq_md(schema) in faq, "「常见问题」那张表就是 core/checkup.faq_md()（跟体检里每一项下面带的那条同一份；改了 FAQ 或配置的中文名要重新生成）",
      "README 里的表跟 faq_md() 对不上")
frows = [x for x in faq.splitlines() if x.startswith("| ") and not x.startswith("| 症状")]
check(frows and frows[0].startswith("| 装了没反应") and "体检" in frows[-1] and 4 <= len(frows) <= 12,
      f"常见问题 {len(frows)} 行：第一行「装了没反应」，最后一行指向体检", [x[:20] for x in frows])
check(all(f"| {e['symptom']} |" in faq for e in ck.FAQ), "体检里带的常见问题（faq.q）都在 README「常见问题」那张表里、一字不差")
hl = [i for i, x in enumerate(rl) if x.startswith("## ")]
check(hl and all(re.fullmatch(r'<a id="[a-z0-9-]+"></a>', rl[i - 1]) for i in hl), "每个二级标题上面都有 <a id>（市场页的标题没有锚点）",
      [rl[i] for i in hl if not re.fullmatch(r'<a id="[a-z0-9-]+"></a>', rl[i - 1])])
cfg_r = sec("常用配置")
rows_ = re.findall(r"^\| (.+?)（`([a-z_.]+)`(?: / `[a-z_.]+`)*） \|", cfg_r, re.M)
check([k for _, k in rows_] == COMMON + ["basic.show_advanced", SEC]
      and all(_d == schema[k.split(".")[0]]["items"][k.split(".")[1]]["description"] for _d, k in rows_[:len(COMMON)])
      and rows_[-1][0] == schema[SEC]["description"],
      f"「常用配置」列的就是默认露出来的 {len(COMMON)} 项（中文名一字不差）+「显示高级项」+「还要调别的」", rows_)
check("显示高级项" in cfg_r and "开启 鱼力max · 说到做到" in cfg_r and "价格" in cfg_r and "照样生效" in cfg_r and "停用" in cfg_r
      and "yield_to_future_task" in cfg_r and f"{REPO}/blob/main/docs/详细说明.md" in cfg_r,
      "「常用配置」写了：其余（含「开启」）收在「显示高级项」里、价格不在配置页显示了、这一轮交给 AstrBot 那个开关在哪；一行完整地址指向 docs/详细说明.md")
bad_words = [w for w in ("让路", "兜底", "熔断", "攒一攒", "尾巴含糊", "观望", "收尾冷却", "约束", "抽取", "到点那句") if w in rd]
check(not bad_words, "README 里没有词表里要换掉的自造词（十.4：让路、熔断、约束、抽取、到点那句……）", bad_words)

print("\n[3b docs/详细说明.md：README 挪出来的那些 —— 章节顺序、锚点、同类插件表、配置全表、指令、接口、测试]")
ORDER = ["它具体做什么", "花多少钱", "和别的插件一起装", "配置", "指令", "面板", "隐私", "已知限制", "给别的插件用的接口", "测试", "鱼力max 系列"]
pos = [next((i for i, t in enumerate(DTITLES) if t.startswith(x)), -1) for x in ORDER]
check(DOC and all(p_ >= 0 for p_ in pos) and pos == sorted(pos) and len(DTITLES) == len(ORDER), "docs 的章节照模板的顺序（统一做法六.1）", list(zip(ORDER, pos)))
dl = DOC.splitlines()
dhl = [i for i, x in enumerate(dl) if x.startswith("## ")]
check(dhl and all(re.fullmatch(r'<a id="[a-z0-9-]+"></a>', dl[i - 1]) for i in dhl), "docs 每个二级标题上面都有 <a id>")
ids, dids = re.findall(r'<a id="([a-z0-9-]+)"></a>', rd), re.findall(r'<a id="([a-z0-9-]+)"></a>', DOC)
check(len(ids) == len(set(ids)) and len(dids) == len(set(dids)), "锚点不重名（README、docs 各自算）", (ids, dids))
check(REPO in DOC.splitlines()[2], "docs 开头一行写着 README 在哪（完整地址）")
co = dsec("和别的插件一起装")
check(yd.md() in co, "「和别的插件一起装」那张表就是 core/yields.md()（跟体检「同类插件」同一份；改了表要重新生成）", "docs 里的表跟 yields.md() 对不上")
check("AstrBot 自带的定时任务另有 N 件" in co and "主动型能力" in co and "主动型 Agent" not in co,
      "和别的插件一起装：写了 AstrBot 自带的定时任务跟本插件的关系（WebUI 上叫「主动型能力」）、面板那一行")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import readme_tables as rt  # noqa: E402

new_tables = rt.tables(d)
check(rt.render(rd, new_tables) == rd and rt.render(DOC, new_tables) == DOC and rt.render(rd.replace("\n", "\r\n"), new_tables) == rd.replace("\n", "\r\n"),
      "tests/readme_tables.py --write 重新生成两张表以后 README、docs 一个字不变（\\n、\\r\\n 两种换行都一样；对不上就跑一次它）")
cfg = dsec("配置")
common_part, adv_part = (cfg.split("### 高级", 1) + [""])[:2]
allkeys = [f"{g}.{k}" for g, v in schema.items() if v.get("type") == "object" for k in v["items"]] + [g for g, v in schema.items() if v.get("type") != "object"]
check(not [k for k in allkeys if f"`{k}`" not in cfg], f"docs 配置一节写了全部 {len(allkeys)} 项（每项写着键名）", [k for k in allkeys if f"`{k}`" not in cfg])
check(all(f"`{k}`" in common_part for k in COMMON) and not [k for k in COMMON if f"`{k}`" in adv_part]
      and not [k for k in allkeys if k not in COMMON and k.rsplit(".", 1)[-1] not in UI and f"`{k}`" in common_part],
      "「常用」那张表就是新手默认看得到的那几项（加上「显示高级项」「还要调别的」）；别的都在「高级」里（「开启」也在高级里）")
check("不在配置页显示" in cfg and "invisible" in cfg, "配置表写明价格三项不在配置页显示（改过的照样生效）")
cmd_sec = dsec("指令")
check(all(f"`/说到做到{x}" in cmd_sec for x in ("`", " 取消", " 全部", " 叫醒", " 体检", " 试")), "指令一节：看、取消、全部、叫醒、体检、试（预览）都在")
api_sec = dsec("给别的插件用的接口")
API_NAMES = ("away", "fishkit_status", "heard", "fishkit_heard")  # 第 5 节另外对 main.py 里的签名
check('get_registered_star("astrbot_plugin_fatfish_promise")' in api_sec and all(f"`{n}(" in api_sec for n in API_NAMES)
      and "cron_manager.list_jobs" in api_sec, "给别的插件用的接口：四个公开方法都写了签名；写了它会去读 AstrBot 的未来任务", API_NAMES)
pn = dsec("面板")
check("体检明细" in pn and "接下来要提醒的" in pn and "花了多少" in pn and "fishkit_panel.js" in pn and "AstrBot 自带的定时任务另有 N 件" in pn
      and "「体检」「花费」「哪里不对」三个页签" in pn and "这一阵" in pn and "去改" in pn and "WebUI 左侧「扩展功能」→「说到做到面板」" in pn,
      "面板一节写的是新面板（体检明细带「去改」、这一阵、接下来要提醒的、花了多少；共用的外壳；面板在 WebUI 左侧「扩展功能」），写明三个页签没了")
ts = dsec("测试")
check("4.29.4" in ts and "4.30.0b2" in ts and "3.10～3.12" in ts and ".github/workflows/test.yml" in ts, "测试一节：CI 跑 4.29.4 / 4.30.0b2、Python 3.10～3.12")
check(not re.search(r"\d+\.\d+\.\d+\s*试用版", rd + DOC), "README / docs 不写「x.y.z 试用版」（版本号只在 metadata / main.py / CHANGELOG 三处）")
GH = "https://github.com/Vegra85/"
check(not re.search(rf"!\[[^\]]*\]\((?!{re.escape(GH)})[^)]+\)", rd + DOC), "图只用作者自己仓库 …/raw/… 的完整地址（WebUI 读本地 README，相对路径显示不出来）")
fb = sec("反馈")
check("743856783" in fb and "743856783" not in rd.replace(fb, "") and "743856783" not in DOC, "作者定的公开反馈群号只放在 README「反馈」一节")
check("抹掉" not in rd and "不用自己抹" in rd, "不再让人报问题前自己把 QQ 号抹掉（日志、体检、面板默认打码）")
check("{{" not in rd and "}}" not in rd and "{{" not in DOC, "README / docs 里没有没填的占位符")

print("\n[4 Python 3.10 / core 不依赖 AstrBot]")
pys = sorted(p for p in d.rglob("*.py") if "__pycache__" not in p.parts)
bad = []
for p in pys:
    src = p.read_text(encoding="utf-8")
    try:
        ast.parse(src, feature_version=(3, 10))
    except SyntaxError as e:
        bad.append(f"{p.name}: {e}")
    if p.name == "test_files.py":
        continue  # 这个文件里列着这些写法（要查的名单），不算用了
    for pat in (r"\btomllib\b", r"typing import .*\bSelf\b", r"datetime\.UTC\b", r"from datetime import .*\bUTC\b", r"TaskGroup", r"asyncio\.timeout\(", r"except\s*\*", r"ExceptionGroup"):
        if re.search(pat, src):
            bad.append(f"{p.name}: {pat}")
check(not bad, f"{len(pys)} 个 .py 都是 3.10 能跑的写法", bad)
core_bad = [p.name for p in (d / "core").glob("*.py") if re.search(r"^\s*(from|import)\s+astrbot", p.read_text(encoding="utf-8"), re.M)]
check(not core_bad, "core/ 不 import astrbot（单测不装 AstrBot 也能跑）", core_bad)
core_fk = [p.name for p in (d / "core").glob("*.py")
           if re.search(r"^\s*(?:from\s+\.+\s*import\s+.*\bfishkit\b|from\s+\.*fishkit\b|import\s+fishkit\b)", p.read_text(encoding="utf-8"), re.M)]
check(not core_fk, "（第 8 批）core/ 也不 import fishkit（单测把 core 当顶层包导入，相对导入越界会挂；体检规则 core/checkup.py 是纯函数）", core_fk)
log_bad = []
for p in pys:
    if p.parent.name == "tests":
        continue  # 测试里的假 astrbot 不算
    src = p.read_text(encoding="utf-8")
    if re.search(r"^\s*import logging\b|getLogger\(|^\s*from\s+astrbot\.core\S*\s+import\s+.*\blogger\b|^\s*from\s+astrbot\s+import\s+.*\blogger\b", src, re.M):
        log_bad.append(p.name)
    if re.search(r"\blogger\.", src) and not re.search(r"^from astrbot\.api import (?:.*\b)?logger\b", src, re.M):
        log_bad.append(p.name + "（用了 logger 却不是从 astrbot.api 来的）")
check(not log_bad, "logger 只从 astrbot.api 来（from astrbot.api import logger）", log_bad)
raw_bad = [str(p.relative_to(d)) for p in d.rglob("*") if p.is_file() and "__pycache__" not in p.parts
           and p.suffix in (".py", ".md", ".json", ".yaml", ".html", ".txt") and (b"\x00" in p.read_bytes() or p.read_bytes().startswith(b"\xef\xbb\xbf"))]
check(not raw_bad, "文件里没有 NUL、开头没有 BOM", raw_bad)

print("\n[5 钩子的规矩]")
tree = ast.parse(main_src)
hooks = []
for node in ast.walk(tree):
    if isinstance(node, ast.AsyncFunctionDef):
        decs = [ast.unparse(x) for x in node.decorator_list]
        if any(x.startswith("filter.") and "command" not in x for x in decs):
            body = [b for b in node.body if not (isinstance(b, ast.Expr) and isinstance(getattr(b, "value", None), ast.Constant))]
            hooks.append((node.name, bool(body) and isinstance(body[0], ast.Try)))
check(hooks and all(ok for _, ok in hooks), f"每个钩子（现在 {len(hooks)} 个，不数个数）的整个身子都包在 try 里（出错只记日志，不冒到 AstrBot）", hooks)
docs_bad = []
for node in ast.walk(tree):
    if isinstance(node, ast.AsyncFunctionDef) and any(ast.unparse(x).startswith("filter.") for x in node.decorator_list):
        ds = ast.get_docstring(node) or ""
        if not ds or "\n" in ds.strip() or len(ds) > 80 or re.search(r"promise-|复查|第 \d+ 批|统一做法|4\.29|4\.30|\.py|[a-z_]+\(", ds):
            docs_bad.append((node.name, ds[:60]))
check(not docs_bad, "（十.4）指令和每个钩子的说明（AstrBot 插件详情页会显示）只留一句给人看的话，开发备注挪成 # 注释", docs_bad)
check({"gate", "on_req", "on_deco", "after_sent", "on_tool", "on_resp"} <= {n for n, _ in hooks},
      "（promise-C1 / 02）调完工具、模型回完（流式兜底）两个钩子也在", [n for n, _ in hooks])
check("on_platform_loaded" in {n for n, _ in hooks} and "@filter.on_platform_loaded()" in main_src and "/{PLUGIN_NAME}/doctor" in main_src
      and '"GET"], "说到做到：体检' in main_src,
      "（第 8 批 体检）平台加载后再体检一遍的钩子在（身子包在 try 里，上一条查过）；面板 doctor 接口（GET、只读）注册了", [n for n, _ in hooks])
lines = main_src.splitlines()
stops = [i for i, x in enumerate(lines) if "event.stop_event()" in x or "event.clear_result()" in x]
check(stops and all(any("release_angel(" in lines[j] for j in range(max(0, i - 3), i)) for i in stops),
      f"停事件 / 清结果的 {len(stops)} 处，前面都先替天使之心收口", [lines[i].strip() for i in stops])
check("mark_as_temp()" in main_src and "extra_user_content_parts.append(TextPart(" in main_src, "状态用临时段加（不进聊天记录）")
check("system_prompt" not in main_src.replace("system_prompt=system", ""), "不改系统提示（破坏缓存）")
pr = {k: eval(v, {"sys": sys}) for k, v in re.findall(r"^(\w+_PRIORITY) = (.+)$", main_src, re.M)}
check(10 ** 6 < pr["GATE_PRIORITY"] < sys.maxsize, "挡消息排在认 AI（sys.maxsize）之后、活人感攒一攒（10 的 6 次方）之前")
check(pr["DECO_PRIORITY"] < 99999 and pr["SENT_PRIORITY"] < 0, "发送前那步排在表情包插件（99999）之后：它加完图再拿掉")
fns = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)}
msg = {name: ast.unparse(x) for name, n in fns.items() for x in n.decorator_list if ast.unparse(x).startswith("filter.event_message_type(")}
check(any("EventMessageType.ALL" in x and "priority=GATE_PRIORITY" in x for x in msg.values())
      and any("EventMessageType.ALL" in x and "priority=TAIL_PRIORITY" in x for x in msg.values()) and pr.get("TAIL_PRIORITY", 0) < -10,
      "（11-27 统一做法一.5 追加输入）入口闸门：每条消息的 handler 跟 GATE_PRIORITY 同级；收尾 handler 排在天使之心（-10 登记「处理中」）之后", msg)
check("fk.gate_in_handler(" in main_src and "origins=None" in main_src and "release_angel(self.context, event, str(g[\"entry\"]))" in main_src,
      "入口挡下只禁止默认链路（fishkit.gate_in_handler，不停事件；来源自己判过 → origins=None），收尾 handler 替天使之心收口")
need = {"gate", "on_req", "on_deco", "after_sent", "on_tool", "on_resp"}
asks = {n for n in need if n in fns and "self._hook_ok(event)" in ast.unparse(fns[n])}
check(asks == need and "fk.hook_allows(" in main_src,
      "（4.29.4 会话管理里关了本插件，钩子照样来）等待钩子、回话请求、发送前、发完、调完工具、模型回完开头都先问 hook_allows", need - asks)
bridge_src = (d / "modules" / "bridge.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*from astrbot\.core\.star\.session_llm_manager import", bridge_src, re.M) and "fk.session_allows(" in bridge_src
      and "fk.family_may_speak(" in bridge_src and "session_ok" in runner_src and "family_ok" in runner_src,
      "（promise-22）会话开关不再靠 SessionServiceManager（4.30 删了）：一律 fishkit.session_allows；主动发之前再问 family_may_speak")
check("import astrbot_plugin" not in main_src and "from astrbot_plugin" not in main_src, "不 import 别的插件（只用 duck typing）")
check("TEST_ENV" in main_src and 'op == "test_clock" and self.test' in main_src, "拨钟只在设了测试环境变量时才让用")
api = {"away": ["self", "umo"], "fishkit_status": ["self", "umo"], "heard": ["self", "umo", "text"], "fishkit_heard": ["self", "umo", "text", "by", "kind"]}
got_api = {n.name: [a.arg for a in n.args.args] for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in api}
check(got_api == api, "（第 6 批 promise-C3）给兄弟插件的公开方法都在、是同步的、参数只认 umo（+ text）：away / fishkit_status / heard / fishkit_heard", got_api)
check("fk.session_persona(" in bridge_src and "async def history(" in bridge_src and "contexts" in bridge_src,
      "（第 5 批 promise-03 / 16）到点那句的人格走 fishkit.session_persona、带最近的聊天（contexts）")
ops = re.search(r"^PANEL_OPS = \((.*?)\)\n", main_src, re.M | re.S)
check(ops and {x.strip().strip('"') for x in ops.group(1).split(",") if x.strip()}
      == {"cancel", "done", "end_hold", "end_awake", "edit", "snooze", "pause", "resume", "preview", "risk_clear", "test_clock",
          "set_conf", "conf_ack", "hold", "unhold"}
      and "op not in PANEL_OPS" in main_src,
      "（统一做法四.6 / 十一）面板的写操作有白名单（PANEL_OPS；第 7 批多一个 risk_clear：手动解除 QQ 风控的暂停；第 9 批多一个 end_awake："
      "临时醒着的「叫醒」；v0.3.0 多 set_conf / conf_ack（改白名单里的配置）、hold / unhold（这一阵）），不在里面的一律「不认识的操作」",
      ops.group(1) if ops else None)


print("\n[6 隐私：没有像真 QQ 号 / 群号的长数字、没有外部链接]")
files = [p for p in d.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".md", ".json", ".yaml", ".html", ".txt")]
long_nums, links = [], []
for p in files:
    s = p.read_text(encoding="utf-8")
    for m in re.finditer(r"(?<![\d.])\d{6,}(?![\d.])", s):
        if m.group(0) not in ("743856783",) and "0123456789" not in m.group(0).translate(str.maketrans("０１２３４５６７８９", "0123456789")):
            long_nums.append(f"{p.relative_to(d)}: {m.group(0)}")
    for m in re.finditer(r"https?://[^\s)\"'<>]+", s):
        u = m.group(0)
        if not (u.startswith("https://github.com/Vegra85") or u.startswith("http://127.0.0.1") or "example.invalid" in u):
            links.append(f"{p.relative_to(d)}: {u}")
check(not long_nums, "没有 6 位以上的数字（测试里的 QQ 号是 10001 这类、群号是 7001 这类）", long_nums[:10])
check(not links, "链接只有作者自己的仓库（和测试里的本机地址）", links[:10])

print("\n[7 兼容检测清单（promise-17）：用到的 AstrBot 内部模块 / 属性，这一版有没有、没有走哪条路（只提示，不算失败）]")
# (要的东西「模块:属性」, 靠它的文件, 那个文件里认它的字, 用来干嘛, 没有时走哪条路)。插件自己 import 的、经 fishkit 用的都列上
COMPAT = [
    ("astrbot.core.agent.message:TextPart", "main.py", "from astrbot.core.agent.message import TextPart", "这一轮的临时段", "这一轮不加状态"),
    ("astrbot.core.utils.session_lock:session_lock_manager", "modules/bridge.py", "astrbot.core.utils.session_lock", "到点那句记进对话记录时加锁",
     "不加锁直接记"),
    ("astrbot.core.star.session_llm_manager:SessionServiceManager", "fishkit.py", "session_service_config", "4.29 的会话停用 / 关 AI（sp 里）",
     "4.30 删了：读 get_config(umo) 的会话覆盖（id_blacklist / provider_settings.enable）"),
    ("astrbot.core.star.session_plugin_manager:SessionPluginManager", "fishkit.py", "session_plugin_config", "4.29 的会话里关插件（钩子不管，要自己问）",
     "4.30 删了：AstrBot 自己按会话过滤钩子（hook_allows 直接放行）"),
    ("astrbot.api:sp", "fishkit.py", '_astr("astrbot.api", "sp")', "读 4.29 的会话开关", "读不到当开着"),
    ("astrbot.api.web:request", "main.py", "from astrbot.api.web import request", "面板接口", "不开面板"),
    ("astrbot.api.event.filter:EventMessageType", "main.py", "filter.EventMessageType.ALL", "入口闸门 / 收尾 handler", "（两版都有；没有就加载不了）"),
    ("astrbot.api.event.filter:on_llm_tool_respond", "main.py", "@filter.on_llm_tool_respond", "send_message_to_user / future_task 的结果",
     "工具那条路不认、不给 future_task 让路"),
    ("astrbot.api.event.filter:on_llm_response", "main.py", "@filter.on_llm_response", "流式那一轮从模型原文里认", "只等发完那一步"),
    ("astrbot.api.event.filter:on_platform_loaded", "main.py", "@filter.on_platform_loaded", "平台加载好以后再体检一遍（第 8 批）",
     "（两版都有；没有就加载不了）"),
    ("astrbot.core.platform.agent_wakeup_event:AgentWakeupEvent", "fishkit.py", '"agent_wakeup"', "4.30 定时任务 / 插件唤醒认成不是真人",
     "4.29.4 没有（它的定时任务不走流水线）：按 CronMessageEvent 认"),
    ("astrbot.core.cron.events:CronMessageEvent", "main.py", "CronMessageEvent", "4.29.4 的定时任务认成不是真人", "按类名 / 平台名 cron 认（不 import）"),
    ("astrbot.core.star.filter.command:CommandFilter", "fishkit.py", "astrbot.core.star.filter.command", "认出指令（指令不算找它）", "按类名认"),
]
check(all((d / f).read_text(encoding="utf-8").count(needle) for _, f, needle, _, _ in COMPAT) and all(len(x) == 5 and x[4] for x in COMPAT),
      f"清单 {len(COMPAT)} 项都真在代码里用着、每项都写了没有时走哪条路")
PROBE = r"""
import importlib, json, sys
out = {}
for spec in json.loads(sys.argv[1]):
    mod, _, attr = spec.partition(":")
    try:
        m = importlib.import_module(mod)
        out[spec] = bool(hasattr(m, attr)) if attr else True
    except Exception as e:  # noqa: BLE001
        out[spec] = False
print("COMPAT=" + json.dumps(out))
"""
try:
    spec = importlib.util.find_spec("astrbot")  # 先只找包在不在（没装就不去导入）
except Exception:  # noqa: BLE001
    spec = None
if spec is None:
    print("  [提示] 没装 AstrBot：这份清单这次没法对（不算失败）")
else:
    import os
    import shutil
    import subprocess
    import tempfile

    # 真的逐个 import：放在子进程里、ASTRBOT_ROOT 指到临时目录（导入 astrbot.core 会建 data 目录、配置、数据库），用完就删
    tmp = tempfile.mkdtemp(prefix="promise_compat_")
    got, why = None, ""
    try:
        cp = subprocess.run([sys.executable, "-c", PROBE, json.dumps([x[0] for x in COMPAT])], cwd=tmp, capture_output=True, text=True,
                            timeout=300, env=dict(os.environ, ASTRBOT_ROOT=tmp))
        line = next((x for x in cp.stdout.splitlines()[::-1] if x.startswith("COMPAT=")), "")
        got = json.loads(line[len("COMPAT="):]) if line else None
        why = "" if got is not None else (cp.stderr.strip().splitlines() or ["没有输出"])[-1][:160]
    except Exception as e:  # noqa: BLE001
        why = repr(e)[:160]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if got is None:
        print(f"  [提示] 这次没对成（{why}）：不算失败")
    else:
        for target, f, _, what, fb in COMPAT:
            print(f"  [提示] {target}（{f}：{what}）：" + ("有" if got.get(target) else f"没有 → {fb}"))

ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
