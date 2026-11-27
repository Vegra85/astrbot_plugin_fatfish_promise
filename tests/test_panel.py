#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""面板统一骨架的单测（第 9 批，鱼力max 统一做法四；不用装 AstrBot）：python tests/test_panel.py [插件目录 默认上一层]
照 test_panel_ops.py 那套假 astrbot 起插件，直接调面板的四个接口（web_state / web_doctor / web_spend / web_action）：
  1 state：默认没有测试号码 / 名字、full=1 有；带 version（= metadata.yaml）/ AstrBot 版本 / 今天的数 / 没记上的（按原因分类）/ 到几点
  2 doctor：三.2 的结构 + 哪里不对 + 让路表；总览里的体检条（汇总、排在前面的问题）；抽取在用思考模型 → 黄条（promise-15）
  3 spend：每个用途一行、带「到上限以后：X 不做了，Y 照常」、今天 / 7 天 / 30 天、按价格折算（没填价格只显示 token）、只有数没有原话
  4 action：白名单（不认识的 op、越界的分钟数、正在发的、非测试环境的 test_clock 都拒绝）；end_awake（临时醒着的「让它回来」）；审计打码
  5 价格三项：basic 组高级、默认按 DeepSeek、代码用 self.c 读、填错的夹住；只用来折算
  6 纯函数：core/spend 的 window / cost / money / count_text / page，core/checkup 的 reject_rows
  7 页面静态检查：桥、没有外网资源、不用浏览器存储、不用浏览器自带的确认框（sandbox 弹不出来）、五个标签页、visibilitychange 暂停轮询、
    显示完整号码 5 分钟自动关、页面发的 op 都在白名单里、调的接口都注册了、页脚、内联脚本语法（装了 node 或 deno 才查）
号码都是编的 5 位以内的数（群 7001 / 7002，人 10001 / 20002 / 90009），名字也是编的。
"""

import asyncio
import importlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import types
from datetime import datetime, timedelta
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
LOGS = []
TMP = Path(tempfile.mkdtemp(prefix="promise_panel_"))
PNAME = "astrbot_plugin_fatfish_promise"


class _Logger:
    def info(self, m):
        LOGS.append(str(m))

    def warning(self, m):
        LOGS.append("WARN " + str(m))

    def debug(self, m):
        LOGS.append("DEBUG " + str(m))


class _Filter:
    EventMessageType = types.SimpleNamespace(ALL="all")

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


class _Req:
    """astrbot.api.web.request：面板接口读 ?full=1 / ?refresh=1 和 POST 的 body"""

    def __init__(self):
        self.query = {}
        self.body = {}

    async def json(self, default=None):
        return dict(self.body) if self.body is not None else default


REQ = _Req()


def _mod(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m
    return m


ASTR_VER = "4.29.4"
_comp = _mod("astrbot.api.message_components", Plain=Plain, At=At)
_api = _mod("astrbot.api", logger=_Logger(), AstrBotConfig=dict, message_components=_comp)
_mod("astrbot.api.event", AstrMessageEvent=object, ResultContentType=_RCT, filter=_Filter(), MessageChain=MessageChain)
_mod("astrbot.api.provider", ProviderRequest=object)
_mod("astrbot.api.star", Context=object, Star=Star, StarTools=StarTools)
_mod("astrbot.api.web", request=REQ)
_mod("astrbot", api=_api, __version__=ASTR_VER)
sys.path.insert(0, str(d.parent))
M = importlib.import_module(f"{d.name}.main")
ck = importlib.import_module(f"{d.name}.core.clock")
SP = importlib.import_module(f"{d.name}.core.spend")
CHK = importlib.import_module(f"{d.name}.core.checkup")

RES = []
BJ = ck.BEIJING
G1, G2 = "napcat:GroupMessage:7001", "napcat:GroupMessage:7002"
AMU, XC, BOSS, BOT = "10001", "20002", "90009", "60006"
P_XC = f"napcat:FriendMessage:{XC}"
NAMES = {AMU: "阿木", XC: "小橙", BOSS: "大刘"}
RAW_IDS = ("7001", "7002", AMU, XC, BOSS)
DAY = datetime(2026, 11, 8, 15, 0, tzinfo=BJ).timestamp()
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
HTML = (d / "views" / "panel" / "index.html").read_text(encoding="utf-8")
MAIN_SRC = (d / "main.py").read_text(encoding="utf-8")
META_VER = re.search(r"^version:\s*\"?v?([\w.\-]+)", (d / "metadata.yaml").read_text(encoding="utf-8"), re.M).group(1)


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


def leaks(text):
    s = str(text)
    return [x for x in RAW_IDS if re.search(rf"(?<!\d){x}(?!\d)", s)] + [x for x in NAMES.values() if x in s]


class Resp:
    def __init__(self, text):
        self.completion_text = text


class Prov:
    """假的模型提供商：fishkit.provider_exists 看 text_chat；体检看 meta().id / get_model()"""

    def __init__(self, pid, model):
        self.pid, self.model = pid, model
        self.provider_config = {"id": pid, "model": model}

    async def text_chat(self, **kw):
        return Resp("")

    def get_model(self):
        return self.model

    def meta(self):
        return types.SimpleNamespace(id=self.pid)


class Ctx:
    def __init__(self, chat=("ds-chat", "deepseek-chat"), provs=()):
        self.sent = []
        self.speak_calls = 0
        self.chat = Prov(*chat) if chat else None
        self.provs = {p[0]: Prov(*p) for p in provs}

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {"admins_id": [BOSS]}

    def get_provider_by_id(self, pid):
        return self.provs.get(pid) or (self.chat if self.chat and pid == self.chat.pid else None)

    def get_all_providers(self):
        return list(self.provs.values()) + ([self.chat] if self.chat else [])

    async def get_using_provider_async(self, umo=None):
        return self.chat

    async def get_current_chat_provider_id(self, umo):
        return self.chat.pid if self.chat else "fake"

    async def llm_generate(self, chat_provider_id=None, prompt=None, system_prompt=None):
        if "现在到点了" in str(prompt):
            self.speak_calls += 1
            return Resp("阿木，交作业的时间到啦")
        return Resp('{"items": []}')

    async def send_message(self, umo, chain):
        self.sent.append(umo)
        return True

    def register_web_api(self, *a, **k):
        pass


def plugin(conf=None, now=DAY, **ctx_kw):
    ctx = Ctx(**ctx_kw)
    p = M.FatfishPromise(ctx, conf if conf is not None else {})
    box = {"t": now}
    p.clock = lambda: box["t"]
    return p, ctx, box


async def state(p, full=False):
    REQ.query, REQ.body = ({"full": "1"} if full else {}), {}
    return await p.web_state()


async def doctor(p, refresh=False):
    REQ.query, REQ.body = ({"refresh": "1"} if refresh else {}), {}
    return await p.web_doctor()


async def spend(p):
    REQ.query, REQ.body = {}, {}
    return await p.web_spend()


async def act(p, **body):
    REQ.query, REQ.body = {}, dict(body)
    return await p.web_action()


def xrow(conv, uid, name, bot):
    """runner 记「没记上」事件用的那份 x（从事件上抄下来的）"""
    return {"conv": conv, "uid": uid, "name": name, "bot": bot, "scene": "group" if "Group" in conv else "private"}


def seed(p, box):
    """一份像真的数据：两件到点的事（群里 / 私聊）、一件没说时间的、一件暂停着的重复的、一条正在生效的约束、一条临时醒着的、
    几条没记上的（各种原因，机器人那句里带着名字和号码）、一次让路、风控暂停"""
    now = box["t"]
    t1, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒阿木交作业", now + 3600, now=now, say="好的阿木 一小时后提醒你交作业")
    t2, _ = p.table.add_task(P_XC, P_XC, "private", XC, "小橙", "叫小橙起床", now + 86400, now=now, say="行 明早叫你")
    pr, _ = p.table.add_promise(G1, G1, "group", AMU, "阿木", "帮他查天气", now=now)
    t3, _ = p.table.add_task(G1, G1, "group", XC, "小橙", "提醒她背单词", now + 5000, repeat="daily", now=now)
    p.table.pause(t3, now, by="面板")
    p.holds.declare(G2, G2, "group", "sleep", "我先睡了 晚安", 120, now=now - 600)
    aw, _ = p.holds.declare(G1, G1, "group", "sleep", "我去睡了", 120, now=now - 1200)
    p.holds.gate(G1, "group", XC, "小橙", True, False, False, "醒醒", now - 60)
    x = xrow(G1, AMU, "阿木", "好的阿木 10001 等会提醒你交作业")
    p.runner._reject_item(x, {"type": "task", "what": "提醒阿木交作业"}, "时间没看懂：「等会」")
    p.runner._reject(x, "timeout", "抽取超时（等了 30 秒）")
    p.runner._reject(xrow(G1, XC, "小橙", "行 明天提醒你 小橙"), "quota", "抽取今天已经调了 100 次（每日上限）")
    p.runner.skipped_ai(xrow(G1, "30003", "隔壁机器人", "好 明天提醒你"))
    p.runner._note(x, "yield", "future_task", f"{p.masker.where(G1)}「阿*」的「交作业」让给了 AstrBot 自带的定时任务（future_task）：「好的阿* 8 点提醒你」")
    p.circuit.hit("napcat", now - 100)
    p.circuit.hit("napcat", now - 50)
    p.save(force=True)
    return {"t1": t1, "t2": t2, "pr": pr, "t3": t3, "aw": aw}


def ledger_day(p, ts):
    return p.ledger.day(ts)


def put_day(p, ts, by):
    """往账本里塞一天（按天 × 用途记的次数和 token）：by = {用途: (调成几次, 失败几次, 没命中, 命中, 输出, 估了几次)}"""
    all_ = {"calls": 0, "fail": 0, "in": 0, "hit": 0, "out": 0, "est": 0}
    out = {}
    for f, (c, fl, i, h, o, e) in by.items():
        b = {"calls": c, "fail": fl, "in": i, "hit": h, "out": o, "est": e}
        out[f] = b
        for k in all_:
            all_[k] += b[k]
    p.ledger.d["days"][ledger_day(p, ts)] = {"all": all_, "by": out, "models": {}, "scopes": {}}


async def main():
    print("[1 state：默认打码、full=1 给原值；顶栏要的版本号、今天的数、没记上的分类、到几点]")
    p, ctx, box = plugin()
    s = seed(p, box)
    r = await state(p)
    st = r.get("data") or {}
    js = json.dumps(st, ensure_ascii=False)
    check(r["status"] == "ok" and not leaks(js), "默认的 state 里没有测试号码、名字（含没记上的原话、临时醒着、风控）", leaks(js))
    check(st.get("version") == M.VERSION == META_VER.lstrip("v") and st.get("astrbot") == ASTR_VER and st.get("name") == "鱼力max · 说到做到",
          "顶栏：插件版本（= metadata.yaml，不写死在单测里）、AstrBot 版本（fishkit.astrbot_version）、中文名", {k: st.get(k) for k in ("version", "astrbot", "name")})
    old = ("pending", "promises", "paused", "past", "counts", "notes", "holds", "events", "now", "now_text", "tz", "caps", "test", "offset", "full",
           "spend", "store", "speak_last", "risk", "send_fail", "doctor", "enabled", "tasks_on", "holds_on")
    check(all(k in st for k in old) and {"live", "hist", "awake"} <= set(st["holds"]), "老键一个没少（e2e、老面板在读）", [k for k in old if k not in st])
    td = st.get("today") or {}
    check(td.get("pending") == 2 and td.get("promises") == 1 and td.get("paused") == 1 and td.get("holds") == 1 and td.get("awake") == 1
          and td.get("rejects") == 5 and set(td.get("tokens") or {}) == {"calls", "fail", "in", "hit", "out", "est"},
          "今天的数：接下来 2 件、没说时间的 1、暂停 1、约束 1、临时醒着 1、今天没记上 5 条（reject / skip / yield）、token", td)
    rj = st.get("rejects") or {}
    cls = [c["cls"] for c in rj.get("classes") or []]
    check(cls == ["quota", "timeout", "time", "ai", "future_task"] and all(c.get("why") and c.get("fix") for c in rj["classes"]),
          "没记上的按原因分类（体检同一个顺序：额度 → 超时 → 时间 → 别家 AI → 让路），每类写着怎么回事、怎么办", cls)
    wh = {c["cls"]: c.get("where") for c in rj["classes"]}
    check("extract.daily_max" in wh["quota"] and "（先打开「显示高级项」）" in wh["quota"] and wh["time"] == "" and "tasks.yield_to_future_task" in wh["future_task"],
          "每类「去哪改」：本插件配置的位置（高级项写着先打开）；时间没看懂那类没有要改的项", wh)
    rec = rj.get("recent") or []
    check(len(rec) == 5 and rec[0]["kind"] == "yield" and all(e.get("label") and e.get("text") for e in rec) and all("阿*" in e["text"] or "小*" in e["text"]
          or "隔*" in e["text"] for e in rec), "最近 20 条（新的在前），每条有原因的说法、打过码的字", [e.get("label") for e in rec])
    check(any(e.get("say") and "阿*" in e["say"] and "10001" not in e["say"] for e in rec), "机器人那句（say）里他的名字只留第一个字、号码打掉",
          [e.get("say") for e in rec])
    live = st["holds"]["live"][0]
    awk = st["holds"]["awake"][0]
    check(re.fullmatch(r"\d\d:\d\d", live.get("until_text") or "") and re.fullmatch(r"\d\d:\d\d", awk.get("awake_until_text") or "")
          and awk.get("until_text"), "约束 / 临时醒着的「到几点」按插件的时区写好（面板在浏览器里，时区可能不一样）", (live.get("until_text"), awk))
    rk = st.get("risk") or []
    check(rk and rk[0]["until"] > box["t"] and re.fullmatch(r"\d\d:\d\d", rk[0].get("until_text") or ""), "风控暂停：until_text 是 HH:MM（黄条「暂停到 HH:MM」）", rk)
    r = await state(p, full=True)
    fj = json.dumps(r["data"], ensure_ascii=False)
    check(r["data"]["full"] is True and AMU in fj and "阿木" in fj and G1 in fj and XC in fj, "full=1：原号、名字、对话原文都在（只在这次返回里）")
    check(not [e for e in p.store.data["events"] if leaks(e.get("text")) or leaks(e.get("say"))] and not [x for x in LOGS if leaks(x)],
          "开过 full 以后：事件、日志里照样没有原号和名字")
    full_logs = [x for x in LOGS if "面板打开了完整号码显示" in x]
    check(len(full_logs) == 1 and not re.search(r"\d", full_logs[0].replace("[说到做到]", "")), "打开那一下记一行日志（不带号码）", full_logs)
    r = await state(p)
    check(r["data"]["full"] is False and not leaks(json.dumps(r["data"], ensure_ascii=False)), "关掉以后又是打码的")

    print("\n[2 doctor：结构、哪里不对、让路表；体检条；抽取在用思考模型 → 黄条（promise-15）]")
    p, ctx, box = plugin(chat=("ds-think", "deepseek-reasoner"))
    seed(p, box)
    check(p.snapshot()["doctor"] is None, "还没查过：总览里的体检条是 None（不在 state 里重查，state 便宜）")
    r = await doctor(p)
    dd = r.get("data") or {}
    check(r["status"] == "ok" and dd.get("items") and all(CHK.valid(x) for x in dd["items"]) and set(dd.get("summary") or {}) == {"error", "warn", "ok", "skip"}
          and dd.get("version") == "v" + M.VERSION and dd.get("astrbot") == ASTR_VER, "doctor：三.2 的结构（每项字段齐、四种状态的汇总、版本号）",
          {k: dd.get(k) for k in ("summary", "version", "astrbot")})
    check(dd.get("faq") and all(f.get("symptom") and f.get("look") and f.get("fix") for f in dd["faq"]) and dd.get("yields")
          and all(y.get("label") and y.get("we") for y in dd["yields"]), "doctor 还带「哪里不对」表和让路表（面板直接画）")
    check(not leaks(json.dumps(dd, ensure_ascii=False)), "doctor 里没有测试号码、名字")
    b = p.snapshot()["doctor"] or {}
    ex = b.get("extract") or {}
    check(b.get("summary") == dd["summary"] and b.get("top") and all(x["status"] in ("error", "warn") for x in b["top"]) and len(b["top"]) <= 3,
          "总览带上次体检的汇总 + 排在最前面的几条问题（体检条写「1 项错误：……」）", b.get("top"))
    check(b.get("thinking") is True and "思考" in ex.get("title", "") and ex.get("where") and "extract.provider_id" in ex["where"],
          "抽取留空、对话模型像思考模型（deepseek-reasoner）→ thinking=True，黄条写着去哪改", b)
    p2, _, _ = plugin({"extract": {"provider_id": "cheap"}}, chat=("ds-think", "deepseek-reasoner"), provs=[("cheap", "deepseek-chat")])
    await doctor(p2)
    b2 = p2.snapshot()["doctor"] or {}
    check(b2.get("thinking") is False and (b2.get("extract") or {}).get("status") == "ok", "抽取选了不开思考的便宜模型 → 没有黄条", b2.get("extract"))
    p3, _, _ = plugin({"extract": {"provider_id": "slow"}}, provs=[("slow", "deepseek-r1")])
    await doctor(p3)
    check((p3.snapshot()["doctor"] or {}).get("thinking") is True, "抽取填的模型像思考模型（r1）→ 也有黄条")
    r = await doctor(p, refresh=True)
    check(r["status"] == "ok" and r["data"]["at"] == int(box["t"]), "?refresh=1 =「重新检查」")

    print("\n[3 spend：每个用途一行、到上限以后、今天 / 7 天 / 30 天、按价格折算、只有数]")
    p, ctx, box = plugin({"extract": {"provider_id": "cheap"}}, provs=[("cheap", "deepseek-chat")])
    seed(p, box)
    now = box["t"]
    put_day(p, now, {"extract": (3, 1, 9000, 3000, 600, 0), "speak": (2, 0, 4000, 0, 100, 1), "preview": (1, 0, 1000, 0, 50, 0)})
    put_day(p, now - 3 * 86400, {"extract": (10, 0, 30000, 10000, 2000, 0)})
    put_day(p, now - 20 * 86400, {"speak": (5, 2, 5000, 0, 500, 0)})
    put_day(p, now - 40 * 86400, {"extract": (99, 0, 99000, 0, 9900, 0)})  # 30 天以外：不算
    r = await spend(p)
    sd = r.get("data") or {}
    rows = {x["id"]: x for x in sd.get("rows") or []}
    check(r["status"] == "ok" and list(rows) == ["extract", "speak", "preview"], "每个用途一行：抽取 / 到点那句 / 预览到点那句", list(rows))
    head = ("id", "name", "what", "model", "calls", "used", "max", "today", "cost", "d7", "d30", "fails", "streak", "trip_until", "after")
    check(all(all(k in x for k in head) for x in rows.values()), "每行：用途、用哪个模型、今天 次数 / 上限、今天 token、估算花费、7 天、30 天、失败 / 熔断",
          [k for k in head if k not in rows["extract"]])
    check(all(x["after"].startswith("到上限以后：") and "不做了" in x["after"] and "照常" in x["after"] for x in rows.values()),
          "每行一句「到上限以后：X 不做了，Y 照常」", [x["after"] for x in rows.values()])
    ex, sk = rows["extract"], rows["speak"]
    check(ex["today"]["in"] == 9000 and ex["today"]["hit"] == 3000 and ex["today"]["out"] == 600 and ex["today"]["tok"] == 12600 and ex["calls"] == 3,
          "今天的 token：输入（没命中缓存）/ 命中缓存 / 输出 分开记", ex["today"])
    check(abs(ex["cost"] - (9000 * 0.15 + 3000 * 0.003 + 600 * 0.6) / 1e6) < 1e-12, "估算花费：按默认价格（DeepSeek：0.15 / 0.003 / 0.6 美元每百万）折算", ex["cost"])
    check(ex["d7"]["calls"] == 13 and ex["d7"]["tok"] == 12600 + 42000 and ex["d30"]["calls"] == 13 and sk["d7"]["calls"] == 2 and sk["d30"]["calls"] == 7
          and sk["d30"]["fail"] == 2, "7 天 / 30 天汇总：3 天前的算进 7 天，20 天前的只算进 30 天，40 天前的都不算", (ex["d7"], sk["d30"]))
    tot = sd.get("total") or {}
    check(tot["today"]["calls"] == 6 and tot["d7"]["calls"] == 16 and tot["d30"]["calls"] == 21, "合计：今天 / 7 天 / 30 天", tot)
    check(sd["headline"].startswith("今天额外花了约 $") and "只算本插件自己调的模型，不含正常回话" in sd["headline"] and "按字数估" in sd["headline"],
          "表上那一句：今天额外花了约 $x（只算本插件自己调的模型，不含正常回话）；有按字数估的写一句", sd["headline"])
    check([x["day"] for x in sd["days"]] == [ledger_day(p, now), ledger_day(p, now - 3 * 86400), ledger_day(p, now - 20 * 86400)],
          "每天一条（新的在前、只列 30 天以内有数的那几天）", sd["days"])
    check(ex["model"] == "cheap（deepseek-chat）" and sk["model"].startswith("留空 = 这个对话正在用的"), "用哪个模型：填了的写提供商和模型名，留空写跟谁",
          (ex["model"], sk["model"]))
    check("extract.daily_max" in ex.get("where", "") and "tasks.speak_daily_max" in sk.get("where", "") and rows["preview"]["where"] == ""
          and "basic.price_miss" in sd.get("price_where", "") and "（先打开「显示高级项」）" in sd["price_where"],
          "上限、价格去哪改（面板不改配置，只写去哪改）", (ex.get("where"), sd.get("price_where")))
    sj = json.dumps(sd, ensure_ascii=False)
    check(not leaks(sj) and "交作业" not in sj and "等会提醒你" not in sj, "花费页只有数：没有原话、没有号码、没有名字", leaks(sj))
    check(sk["used"] == 3 and sk["calls"] == 2 and sk["own"] == 2, "到点那句：跟上限比的数含预览（3），自己名下调成了 2 次", (sk["used"], sk["calls"]))
    p.spend.st["trip"]["extract"] = {"n": 5, "until": now + 300}
    r = await spend(p)
    ex = {x["id"]: x for x in r["data"]["rows"]}["extract"]
    check(ex["trip_until"] == int(now + 300) and re.fullmatch(r"\d\d:\d\d", ex.get("trip_text") or ""), "熔断着：写明停到几点（插件时区的 HH:MM）", ex.get("trip_text"))
    p0, _, b0 = plugin({"basic": {"price_miss": 0, "price_hit": 0, "price_out": 0}, "extract": {"daily_max": 0}})
    put_day(p0, b0["t"], {"speak": (1, 0, 1200, 0, 30, 0)})
    r = await spend(p0)
    sd0 = r["data"]
    rows0 = {x["id"]: x for x in sd0["rows"]}
    check(sd0["priced"] is False and all(x["cost"] is None for x in rows0.values()) and "没填价格，只显示 token" in sd0["headline"] and "1230" in sd0["headline"],
          "价格三项都填 0：不折算，只显示 token（表上那一句也是）", sd0["headline"])
    check(rows0["extract"]["on"] is False and rows0["extract"]["max"] == 0 and rows0["speak"]["on"] is True, "上限填了 0：这一行标成关（这一处不调模型）")
    p1, _, b1 = plugin()
    r = await spend(p1)
    check(r["status"] == "ok" and r["data"]["headline"].startswith("今天还没额外调模型"), "还没调过：写「今天还没额外调模型」", r["data"]["headline"])
    p1.spend_page = None  # 出错 → 一句人话，不冒异常
    r = await spend(p1)
    check(r["status"] == "error" and "读花费出错" in r.get("message", ""), "spend 出错：回一句人话（日志里有原因）", r)

    print("\n[4 action：白名单、参数校验、正在发的不让动、测试拨钟、end_awake、审计打码]")
    p, ctx, box = plugin()
    s = seed(p, box)
    n1 = s["t1"]["n"]
    for body in ({"op": "删库"}, {"op": ""}, {}, {"op": "CANCEL", "n": n1}, {"op": "test_clock", "offset": 3600}):
        r = await act(p, **body)
        check(r["status"] == "error" and "不认识的操作" in r.get("message", ""), f"不在白名单的 {body!r} → 拒（test_clock 只在测试环境变量下）", r)
    check(getattr(p.clock, "offset", None) is None, "（拨钟被拒以后钟没动）")
    for m in (0, -1, 1441, 99999, "十分钟", None, 10.5, True):
        r = await act(p, op="snooze", n=n1, minutes=m)
        check(r["status"] == "error" and "1～1440" in r.get("message", ""), f"推迟 {m!r} 分钟 → 拒（1～1440 的整数）", r.get("message"))
    for when in ("", "明" * 41):
        r = await act(p, op="edit", n=n1, when=when, confirm=True)
        check(r["status"] == "error", f"改时间的说法「{when[:6]}…」→ 拒（空的、超过 40 个字）", r.get("message"))
    p.runner.firing.add(n1)
    for op, extra in (("edit", {"when": "明早8点", "confirm": True}), ("snooze", {"minutes": 10}), ("preview", {"confirm": True})):
        due = s["t1"]["due"]
        r = await act(p, op=op, n=n1, **extra)
        check(r["status"] == "error" and "正在发" in r.get("message", "") and s["t1"]["due"] == due, f"{op}：正在发的那件 → 「正在发，稍后再改」", r)
    p.runner.firing.discard(n1)
    check(ctx.speak_calls == 0, "（正在发时点预览：没叫模型）")
    errs, cu = {}, p.circuit.until("napcat", box["t"])
    for op in M.PANEL_OPS:
        r = await act(p, op=op)
        first_step = r.get("status") == "ok" and (r.get("data") or {}).get("need_confirm")  # 两步的第一步（只说会动什么，不改）
        if not first_step and (r.get("status") != "error" or "出错了" in r.get("message", "")):
            errs[op] = r
    check(not errs and p.circuit.until("napcat", box["t"]) == cu,
          "白名单里每个 op 不带参数：要么一句人话的 error，要么是两步里的第一步（不改东西）；没有一个抛异常", errs)
    p.test = True
    r = await act(p, op="test_clock", offset=120)
    check(r["status"] == "ok" and r["data"]["offset"] == 120, "测试环境里 test_clock 照旧能用（e2e 拨钟）", r.get("message"))
    p.test = False
    aw = s["aw"]
    live = p.snapshot()["holds"]["live"][0]
    r = await act(p, op="end_awake", id=live["id"])
    check(r["status"] == "error" and "临时醒着" in r["message"] and p.holds.live(G2, box["t"]), "end_awake 给的是正在生效的那条 → 拒（那条用「让它回来」）", r)
    r = await act(p, op="end_awake", id="没有这一条")
    check(r["status"] == "error", "end_awake 给的编号不存在 → 拒", r)
    check(p.holds.awake(G1, box["t"]) is not None, "（准备）这个群正临时醒着")
    r = await act(p, op="end_awake", id=aw["id"])
    ev = [e for e in p.store.data["events"] if e.get("audit") and e.get("op") == "end_awake"]
    check(r["status"] == "ok" and p.holds.awake(G1, box["t"]) is None and not r["data"]["holds"]["awake"] and ev and p.masker.where(G1) in ev[-1]["text"]
          and "不再接着睡" in ev[-1]["text"] and not leaks(ev[-1]["text"]), "end_awake：临时醒着结束（不再接着睡），记一条打码的审计（在哪是编号）", (r.get("message"), ev[-1:]))
    box["t"] += 3600
    await p.runner.round()
    check(not p.holds.live(G1, box["t"]), "结束以后：到点也不再接着睡")
    r = await act(p, op="end_awake", id=aw["id"])
    check(r["status"] == "error", "再点一次 → 没有了")
    r = await act(p, op="snooze", n=n1, minutes=10, full=1)
    check(r["status"] == "ok" and AMU in json.dumps(r["data"], ensure_ascii=False) and r["data"]["full"] is True,
          "操作带 full=1：回来的新总览是原样（面板开着「显示完整号码」时接着画）")
    au = [e for e in p.store.data["events"] if e.get("audit")]
    check(au and all(e.get("masked") and not leaks(e["text"]) for e in au), "每条审计都打过码（full=1 的那次也是）", au[-3:])

    print("\n[5 价格三项：basic 组高级、默认按 DeepSeek、代码用 self.c 读、只用来折算]")
    B = SCHEMA["basic"]["items"]
    keys = ["price_miss", "price_hit", "price_out"]
    check(list(B)[-3:] == keys and all(B[k]["type"] == "float" and B[k].get("condition") == {"show_advanced": True} for k in keys),
          "三项都在 basic 组最后（老键位置不动）、float、挂在「显示这一组的高级项」下面", list(B)[-4:])
    check([B[k]["default"] for k in keys] == [M.PRICE_MISS, M.PRICE_HIT, M.PRICE_OUT] == [0.15, 0.003, 0.6],
          "默认按 DeepSeek（跟活人感一样）：配置说明的默认值 = 代码的默认值", [B[k]["default"] for k in keys])
    check(all("折算" in B[k]["hint"] for k in keys) and "只用来" in B["price_miss"]["hint"] and "填 0" in B["price_out"]["hint"],
          "说明写着只用来折算（不影响上限）、三项都填 0 = 只显示 token")
    lits = dict(re.findall(r'self\.c\("basic", "(price_\w+)", ([\d.]+)\)', MAIN_SRC))
    check(lits == {"price_miss": "0.15", "price_hit": "0.003", "price_out": "0.6"}, "main.py 用 self.c(\"basic\", …) 读、写的默认值跟配置说明一样", lits)
    pp, _, _ = plugin({"basic": {"price_miss": -1, "price_hit": "乱填", "price_out": float("nan")}})
    check(pp._prices() == (0.0, 0.003, 0.6), "填错的：负数当 0、不是数 / NaN 退回默认值", pp._prices())
    pp, _, _ = plugin({"basic": {"price_miss": 1e9, "price_hit": "0.01", "price_out": 2}})
    check(pp._prices() == (M.PRICE_MAX, 0.01, 2.0), "填得离谱的夹到上限；字符串的数也认", pp._prices())
    check("price" not in json.dumps(p.snapshot()["spend"], ensure_ascii=False) and "price" not in MAIN_SRC.split("def spend_view")[1].split("def _hm")[0],
          "价格不进名额的计算（spend_view / 上限都不看它）")

    print("\n[6 纯函数：core/spend 的花费页、core/checkup 的没记上分类]")
    days = {"2026-11-08": {"all": {"calls": 2, "in": 100, "hit": 50, "out": 10}, "by": {"extract": {"calls": 2, "in": 100, "hit": 50, "out": 10}}},
            "2026-11-02": {"all": {"calls": 1, "in": 10}, "by": {"speak": {"calls": 1, "in": 10}}},
            "2026-11-01": {"all": {"calls": 9}, "by": {"speak": {"calls": 9}}},
            "2026-11-09": {"all": {"calls": 7}, "by": {"extract": {"calls": 7}}},
            "坏的": {"all": {"calls": 5}}, "2026-10-01": "也不是对象"}
    w = SP.window(days, "2026-11-08", 7)
    check(w["all"]["calls"] == 3 and w["extract"]["calls"] == 2 and w["speak"]["calls"] == 1 and w["preview"]["calls"] == 0,
          "window：最近 7 天含今天（11-02 ~ 11-08）；明天的、坏日期、不是对象的都跳过", w["all"])
    check(SP.window(days, "2026-11-08", 1)["all"]["calls"] == 2 and SP.window(days, "乱写", 7)["all"]["calls"] == 0 and SP.window(None, "2026-11-08", 7)["all"]["calls"] == 0,
          "window：今天 1 天；今天认不出 / 没有账本 → 全是 0")
    M1 = 10 ** 6  # 一百万 token（文件里不写 6 位以上的连续数字）
    check(SP.cost({"in": M1, "hit": M1, "out": M1}, (0.15, 0.003, 0.6)) == 0.753 and SP.cost({"in": 5}, (0, 0, 0)) is None
          and SP.cost({"in": 5}, ("x", None, -1)) is None and SP.cost({"in": M1}, (float("inf"), 0, 0)) is None,
          "cost：按三项价格折算；全是 0 / 填错 / 无穷 → None（只显示 token）")
    check([SP.money(x) for x in (None, 0, 0.00005, 0.0012, 0.034, 12.5)] == ["", "$0", "不到 $0.0001", "$0.0012", "$0.03", "$12.50"], "money：几种大小的写法")
    check([SP.count_text(x) for x in (0, 980, 10000, 12345, 2 * 10 ** 8, -5, "乱")] == ["0", "980", "1万", "1.2万", "2亿", "0", "0"],
          "count_text：一万以上写「万」「亿」（面板上不出现一长串数字）")
    pg = SP.page(days, "2026-11-08", {"extract": {"used": 2, "max": 300, "hourly_max": 30}, "speak": {"used": 1, "max": 0}}, (0.15, 0.003, 0.6),
                 after={"extract": "到上限以后：X 不做了，Y 照常"})
    rr = {x["id"]: x for x in pg["rows"]}
    check([x["id"] for x in pg["rows"]] == list(SP.PURPOSES) and rr["extract"]["on"] and not rr["speak"]["on"] and rr["preview"]["max"] == 0
          and rr["extract"]["after"] == "到上限以后：X 不做了，Y 照常" and pg["priced"] and pg["days"][0]["day"] == "2026-11-08",
          "page：三行齐全（没给 view 的那行全是 0）、上限 0 = 关、after 原样带上、每天一条", pg["days"])
    check(SP.headline({"calls": 0}, (1, 1, 1)).startswith("今天还没额外调模型") and "约 1.2万 token" in SP.headline({"calls": 1, "in": 12000}, (0, 0, 0)),
          "headline：没调过 / 没填价格的说法")
    evs = [{"t": DAY - 60, "kind": "reject", "cat": "when"}, {"t": DAY - 30, "kind": "reject", "cat": "past"}, {"t": DAY - 10, "kind": "reject", "cat": "quote"},
           {"t": DAY - 5, "kind": "yield", "cat": "future_task"}, {"t": DAY - 1, "kind": "reject", "cat": "daily"}, "不是事件", None]
    rows = CHK.reject_rows(evs, DAY, BJ, SCHEMA)
    check([r["cls"] for r in rows] == ["full", "time", "check", "future_task"] and next(r for r in rows if r["cls"] == "time")["n"] == 2
          and next(r for r in rows if r["cls"] == "time")["last_text"] == "今天 14:59", "reject_rows：按体检同一个顺序分类、数条数、写最近一次", rows)
    check(all(r["level"] in ("ok", "warn") and r["why"] and r["fix"] for r in rows) and next(r for r in rows if r["cls"] == "full")["ref"] == "plugin:tasks.max_pending"
          and next(r for r in rows if r["cls"] == "full")["where"] == CHK.pwhere(SCHEMA, "tasks.max_pending"), "每类：级别、怎么回事、怎么办、去哪改（跟体检同一份）")
    check(CHK.reject_rows([], DAY, BJ, SCHEMA) == [] and CHK.reject_rows(None) == [], "没有没记上的 → 空表")

    print("\n[7 页面（views/panel/index.html）静态检查：统一做法四.1 / 四.3 / 四.4]")
    check("AstrBotPluginView" in HTML and "AstrBotPluginPage" in HTML, "用两个版本都有的桥（AstrBotPluginView，别名 AstrBotPluginPage）")
    ext = re.findall(r"<(?:script|link|img|iframe|source|video|audio|embed|object)\b[^>]*\b(?:src|href|data)\s*=\s*[\"']?(?:https?:)?//[^\"'\s>]*", HTML, re.I)
    check(not ext and not re.search(r"url\(\s*[\"']?(?:https?:)?//", HTML, re.I) and not re.search(r"@import", HTML, re.I), "不引外网的脚本 / 样式 / 字体 / 图片", ext)
    urls = re.findall(r"https?://[^\s\"'<>）)]+", HTML)
    check(urls and all(u.startswith("https://github.com/Vegra85/") for u in urls), "页面里出现的网址只有作者自己的仓库（README、反馈）", urls)
    hrefs = re.findall(r"\bhref\s*=\s*[\"']([^\"']*)", HTML, re.I)
    check(all(not re.match(r"(?:https?:)?//", h) or h.startswith("https://github.com/Vegra85/") for h in hrefs), "href 也只指向作者自己的仓库", hrefs)
    check(not re.search(r"\b(?:localStorage|sessionStorage|indexedDB)\b|document\.cookie", HTML),
          "不用浏览器存储（两版都放在 sandbox iframe 里，一碰就抛）：开关、停在哪个标签都不存")
    check(not re.search(r"(?<![\w.$])(?:window\.)?(?:confirm|alert|prompt)\s*\(", HTML),
          "不用浏览器自带的确认框（sandbox 没有 allow-modals：confirm() 直接返回 false）—— 用页面里自己画的确认框")
    check(not re.search(r"\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource", HTML), "只经过桥（apiGet / apiPost）跟后端说话，不自己发请求")
    tabs = dict((v, k) for k, v in re.findall(r'data-tab="(\w)"[^>]*>([^<]+)</button>', HTML))
    check(set(tabs) == {"体检", "总览", "说到做到", "花费", "哪里不对"} and all(f'id="sec-{k}"' in HTML for k in tabs.values()),
          "五个标签页：体检 / 总览 / 说到做到 / 花费 / 哪里不对（每个都有自己的一块）", tabs)
    check("visibilitychange" in HTML and re.search(r'document\.visibilityState\s*===\s*"hidden"\)\s*return', HTML) and "POLL = 15 * 1000" in HTML,
          "15 秒轮询；标签页不在前台（visibilityState）时暂停，回到前台马上刷一次")
    check(re.search(r"if \(busy \|\| asking \|\| \(editing && Date\.now\(\) - editing\.at < EDIT_IDLE\)\) return", HTML) and "EDIT_IDLE = 2 * 60 * 1000" in HTML,
          "正在操作、确认框开着、正在改时间时不刷（改时间的框开着 2 分钟没动才照常刷，写了一半的字留着）")
    check("FULL_MS = 5 * 60 * 1000" in HTML and re.search(r"if \(ms <= 0\) \{\s*setFull\(false\)", HTML) and "正在显示完整号码，截图前记得关" in HTML
          and re.search(r"full \? \{ full: 1 \}", HTML), "显示完整号码：默认关、打开时 state 带 full=1、顶上黄条「截图前记得关」、5 分钟自动关")
    check(re.search(r"i < 50 && !\(window\.AstrBotPluginView", HTML) and "sleep(100)" in HTML and "这个页面要在 AstrBot 的插件页面里打开" in HTML
          and "sleep(5000)" in HTML, "等桥最多 5 秒，等不到说一句「这个页面要在 AstrBot 的插件页面里打开」")
    check('html[data-theme="dark"]' in HTML and "prefers-color-scheme: dark" in HTML and re.search(r"\.wrap \{ overflow-x:auto", HTML),
          "跟 AstrBot 的 data-theme（深色）；表格外面套横向滚动（窄屏）")
    check("号码默认打码；面板只给 AstrBot 管理员看" in HTML and "https://github.com/Vegra85/astrbot_plugin_fatfish_promise" in HTML,
          "页脚：README / 反馈（作者自己的仓库）+「号码默认打码；面板只给 AstrBot 管理员看」")
    check(not re.search(r"\bv\d+\.\d+\.\d+", HTML) and "鱼力max · 说到做到" in HTML, "版本号不写死在页面里（顶栏从 state 读）；标题是中文名")
    ops = set(re.findall(r'\bop:\s*"(\w+)"', HTML))
    want = {"cancel", "done", "end_hold", "end_awake", "edit", "snooze", "pause", "resume", "preview", "risk_clear"}
    check(ops <= set(M.PANEL_OPS) and want <= ops and "test_clock" not in ops, "页面发的 op 都在后端白名单里（拨钟不在页面上）", sorted(ops ^ want))
    gets, posts = set(re.findall(r'apiGet\("(\w+)"', HTML)), set(re.findall(r'apiPost\("(\w+)"', HTML))
    check(gets == {"state", "doctor", "spend"} and posts == {"action"} and all(f'f"/{{PLUGIN_NAME}}/{ep}"' in MAIN_SRC for ep in gets | posts),
          "页面调的接口（state / doctor / spend 读、action 写）后端都注册了", (gets, posts))
    need = ("改时间", "推迟 ", "暂停", "恢复", "预览这句", "标做完", "取消", "让它回来", "QQ 风控：主动发消息暂停到", "解除", "临时醒着", "没记上的", "让路记录",
            "用哪个模型", "今天 次数 / 上限", "今天 token（输入 / 命中缓存 / 输出）", "估算花费", "7 天", "30 天", "失败 / 熔断", "r.after", "重新检查", "症状")
    check(all(k in HTML for k in need),
          "说到做到页的按钮和几块（改时间 / 推迟 / 暂停 / 恢复 / 预览 / 标做完 / 取消 / 让它回来 / 风控解除 / 临时醒着 / 没记上的 / 让路记录）、"
          "花费页的表头和每行「到上限以后」、体检的重新检查、哪里不对的症状都在", [k for k in need if k not in HTML])
    scripts = [b for a, b in re.findall(r"<script\b([^>]*)>(.*?)</script>", HTML, re.S | re.I) if "src=" not in a.lower() and b.strip()]
    check(len(scripts) == 1, "单文件：只有一段内联脚本（不引别的文件）", len(scripts))
    node, deno = shutil.which("node"), shutil.which("deno")
    if not (node or deno):
        print("  [提示] 没装 node / deno：内联脚本的语法这次没查（契约检查会用 node --check 查；不算失败）")
    else:
        tmp = Path(tempfile.mkdtemp(prefix="promise_js_"))
        try:
            bad = []
            for i, body in enumerate(scripts):
                fp = tmp / f"s{i}.js"
                fp.write_text(body, encoding="utf-8")
                if node:
                    cp = subprocess.run([node, "--check", str(fp)], capture_output=True, text=True, timeout=120)
                else:  # deno：交给 new Function 解析（只解析、不执行）
                    chk = tmp / "chk.js"
                    chk.write_text("new Function(Deno.readTextFileSync(Deno.args[0]));", encoding="utf-8")
                    cp = subprocess.run([deno, "run", "--quiet", f"--allow-read={tmp}", str(chk), str(fp)], capture_output=True, text=True, timeout=300)
                if cp.returncode:
                    bad.append((cp.stderr or cp.stdout or "").strip()[:300])
            check(not bad, f"内联脚本语法没问题（{'node --check' if node else 'deno 解析'}）", bad)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
