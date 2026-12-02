#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""面板统一骨架的单测（第 9 批，鱼力max 统一做法四；不用装 AstrBot）：python tests/test_panel.py [插件目录 默认上一层]
照 test_panel_ops.py 那套假 astrbot 起插件，直接调面板的四个接口（web_state / web_doctor / web_spend / web_action）：
  1 state：默认没有测试号码 / 名字、full=1 有；带 version（= metadata.yaml）/ AstrBot 版本 / 今天的数 / 没记上的（按原因分类）/ 到几点
  2 doctor（v0.3.0 照十.1 / 十.2）：三.2 的结构（五级）+ headline（一句话状态）+ peers（同类插件）+ 要处理 / 建议的项带 faq；
    不再带整张常见问题表和同类插件表；state 里顺带上次体检的汇总和一句话状态
  3 spend：每个用途一行、带「到上限以后：X 不做了，Y 照常」、今天 / 7 天 / 30 天、按价格折算（没填价格只显示 token）、只有数没有原话；
    面板外壳读的 brief / use / today_text / paused / tokens_text / d7_text / after_cap / money（约 ¥x）/ notes
  4 action：白名单（不认识的 op、越界的分钟数、正在发的、非测试环境的 test_clock 都拒绝）；end_awake（临时醒着的「让它回来」）；审计打码
  5 价格三项：basic 组高级、默认按 DeepSeek、代码用 self.c 读、填错的夹住；只用来折算
  6 纯函数：core/spend 的 window / cost / money / count_text / page，core/checkup 的 reject_rows
  7 页面静态检查（v0.3.0 起用共用的面板外壳 fishkit_panel.js，统一做法十.2）：index.html 只引同目录的 fishkit_panel.js、调 FishPanel.mount；
    没有外网资源、不用浏览器存储、不用浏览器自带的确认框（sandbox 弹不出来）；没有「体检 / 花费 / 哪里不对」页签；
    「最有用的那一块」= 接下来要提醒的 + 「AstrBot 未来任务页里还有 N 件」；页面发的 op 都在白名单里、调的接口都注册了；内联脚本语法（装了 node 或 deno 才查）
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
    # 前后挨着数字、字母、小数点的不算（随机的到点时间戳小数部分可能正好是「.7002」、随机 id 里可能有「e7002f」，以前偶尔误报）
    # 没过时带上前后几个字，好看出是哪儿来的
    hits = [s[max(0, m.start() - 24):m.end() + 8] for x in RAW_IDS for m in re.finditer(rf"(?<![0-9A-Za-z.]){x}(?![0-9A-Za-z])", s)]
    return hits + [x for x in NAMES.values() if x in s]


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
    check(cls == ["timeout", "quota", "future_task", "time", "ai"] and all(c.get("why") and c.get("fix") for c in rj["classes"]),
          "没记上的按原因分类（体检同一个顺序：认得太慢 → 次数到了 → 交给 AstrBot → 时间 → 别家 AI），每类写着怎么回事、怎么办", cls)
    wh = {c["cls"]: c.get("where") for c in rj["classes"]}
    check("「认它答应了什么：每天最多调几次模型」" in wh["quota"] and "「每个对话每小时最多认几次」" in wh["quota"]
          and "（先打开这一组的「显示高级项」）" in wh["quota"] and wh["time"] == ""
          and "「AstrBot 的定时任务这一轮定了，这一轮就不记」" in wh["future_task"] and wh["quota"].startswith("插件卡片上的齿轮 →"),
          "每类「去哪改」：fishkit 的写法（插件卡片上的齿轮 → 组 →「项名」，细项写着先打开这一组的「显示高级项」）；次数到了两项都写；时间没看懂那类没有要改的项", wh)
    check("astrbot_cron" in st and st["astrbot_cron"] is None,
          "（十.7）state 带 astrbot_cron：这个假 AstrBot 没有 cron_manager → None（面板就不显示「AstrBot 未来任务页里还有 N 件」那一行）", st.get("astrbot_cron"))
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
    print("  -- （十.7）AstrBot「未来任务」页里有几件：走 context.cron_manager.list_jobs()（AstrBot 进程里的公开接口），读不到就不显示 --")
    pc, ctxc, boxc = plugin()
    calls = []

    class Job:
        def __init__(self, enabled):
            self.enabled, self.name, self.payload = enabled, "提醒阿木 10001", {"session": G1}

    async def list_jobs(job_type=None):
        calls.append(job_type)
        return [Job(True), Job(True), Job(False)]

    ctxc.cron_manager = types.SimpleNamespace(list_jobs=list_jobs)
    sc = (await state(pc))["data"]
    check(sc["astrbot_cron"] == {"n": 2, "off": 1} and not leaks(json.dumps(sc["astrbot_cron"], ensure_ascii=False)),
          "开着的 2 件、停用的 1 件（只给件数：任务的名字、会话不往面板送）", sc["astrbot_cron"])
    await state(pc)
    check(len(calls) == 1, "30 秒里再读 state：用上次的数（不每次都去问 AstrBot）", calls)
    await act(pc, op="snooze", n=999, minutes=10)
    check(pc.snapshot()["astrbot_cron"] == {"n": 2, "off": 1}, "写操作回来的新 state 也带着（外壳拿它直接重画）")

    async def boom(job_type=None):
        raise RuntimeError("db locked")

    pe_, ctxe, _ = plugin()
    ctxe.cron_manager = types.SimpleNamespace(list_jobs=boom)
    check((await state(pe_))["data"]["astrbot_cron"] is None, "list_jobs 出错 → None（面板就不显示那一行；state 照常）")
    pe2, ctxe2, _ = plugin()
    ctxe2.cron_manager = None
    check((await state(pe2))["data"]["astrbot_cron"] is None, "AstrBot 没有 cron_manager → None")
    check("cron_manager" in MAIN_SRC and "list_jobs" in MAIN_SRC and not re.search(r"\.db\b|sqlite|data_v\d", MAIN_SRC),
          "只走 AstrBot 的公开接口，不读它的数据库文件")
    r = await state(p, full=True)
    fj = json.dumps(r["data"], ensure_ascii=False)
    check(r["data"]["full"] is True and AMU in fj and "阿木" in fj and G1 in fj and XC in fj, "full=1：原号、名字、对话原文都在（只在这次返回里）")
    check(not [e for e in p.store.data["events"] if leaks(e.get("text")) or leaks(e.get("say"))] and not [x for x in LOGS if leaks(x)],
          "开过 full 以后：事件、日志里照样没有原号和名字")
    full_logs = [x for x in LOGS if "面板打开了完整号码显示" in x]
    check(len(full_logs) == 1 and not re.search(r"\d", full_logs[0].replace("[说到做到]", "")), "打开那一下记一行日志（不带号码）", full_logs)
    r = await state(p)
    check(r["data"]["full"] is False and not leaks(json.dumps(r["data"], ensure_ascii=False)), "关掉以后又是打码的")

    print("\n[2 doctor：五级、一句话状态、同类插件、带常见问题；state 里顺带汇总（v0.3.0，十.1 / 十.2）]")
    p, ctx, box = plugin(chat=("ds-think", "deepseek-reasoner"))
    seed(p, box)
    check(p.snapshot()["doctor"] is None, "还没查过：state 里的体检汇总是 None（不在 state 里重查，state 便宜）")
    r = await doctor(p)
    dd = r.get("data") or {}
    check(r["status"] == "ok" and dd.get("items") and all(CHK.valid(x) for x in dd["items"])
          and set(dd.get("summary") or {}) == {"error", "warn", "info", "ok", "skip"}
          and dd.get("version") == "v" + M.VERSION and dd.get("astrbot") == ASTR_VER, "doctor：三.2 的结构（每项字段齐、五级的汇总、版本号）",
          {k: dd.get(k) for k in ("summary", "version", "astrbot")})
    check(isinstance(dd.get("headline"), str) and dd["headline"] and isinstance(dd.get("peers"), dict) and "faq" not in dd and "yields" not in dd,
          "doctor 带 headline（一句话状态）、peers（同类插件）；不再带整张常见问题表和同类插件表（面板外壳只画体检明细）", {k: dd.get(k) for k in ("headline", "peers")})
    qs = {e["symptom"] for e in CHK.FAQ}
    check(all(x["faq"]["q"] in qs for x in dd["items"] if x.get("faq")) and all(x.get("faq") for x in dd["items"] if x["status"] in ("error", "warn") and
                                                                                 x["id"].startswith(("model.", "spend.", "platform.", "tz"))),
          "要处理 / 建议的项带常见问题（q 跟 README 一字不差）", [(x["id"], x.get("faq")) for x in dd["items"] if x["status"] in ("error", "warn")])
    check(not leaks(json.dumps(dd, ensure_ascii=False)), "doctor 里没有测试号码、名字")
    b = p.snapshot()["doctor"] or {}
    check({k: b.get(k) for k in dd["summary"]} == dd["summary"] and b.get("headline") == dd["headline"],
          "state 顺带上次体检的五级汇总和一句话状态（跟 doctor 一样）", b)
    ex = next((x for x in dd["items"] if x["id"] == "model.extract"), {})
    check(ex.get("status") == "info" and "像思考模型" in ex.get("title", "") and "「认它答应了什么用哪个模型（选个便宜的）」" in ex.get("where", "")
          and ex.get("go", {}).get("kind") == "conf" and ex["go"].get("special") == "select_provider" and ex.get("first"),
          "认它答应了什么的模型留空、对话模型像思考模型（deepseek-reasoner）→ 提示（十.1：没另选便宜模型），写着像思考模型、去哪改", ex)
    p2, _, _ = plugin({"extract": {"provider_id": "cheap"}}, chat=("ds-think", "deepseek-reasoner"), provs=[("cheap", "deepseek-chat")])
    d2 = (await doctor(p2))["data"]
    check(next(x for x in d2["items"] if x["id"] == "model.extract")["status"] == "ok", "选了不开思考的便宜模型 → 正常")
    p3, _, _ = plugin({"extract": {"provider_id": "slow"}}, provs=[("slow", "deepseek-r1")])
    d3 = (await doctor(p3))["data"]
    x3 = next(x for x in d3["items"] if x["id"] == "model.extract")
    check(x3["status"] == "warn" and x3.get("faq") and d3["headline"].startswith("有 "),
          "自己选的模型像思考模型（r1）→ 建议（亮黄条），带常见问题，一句话状态写着「有 N 条建议」", (x3, d3["headline"]))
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
    check(r["status"] == "ok" and list(rows) == ["extract", "speak", "preview"], "每个用途一行：认它答应了什么 / 提醒时说的那句话 / 预览", list(rows))
    head = ("id", "name", "what", "model", "calls", "used", "max", "today", "cost", "d7", "d30", "fails", "streak", "trip_until", "after")
    check(all(all(k in x for k in head) for x in rows.values()), "每行：用途、用哪个模型、今天 次数 / 上限、今天 token、估算花费、7 天、30 天、失败 / 连续失败先停",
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
    check("「认它答应了什么：每天最多调几次模型」" in ex.get("where", "") and "「提醒时说的那句话：每天最多叫模型写几句」" in sk.get("where", "")
          and rows["preview"]["where"] == "" and "不在配置页显示" in sd.get("price_where", ""),
          "上限去哪改（fishkit 的位置表；外壳画在每一路下面）；价格写明不在配置页显示了（十.3）", (ex.get("where"), sd.get("price_where")))
    br = sd.get("brief") or {}
    check(br == {"calls": 6, "cap": ex["max"] + sk["max"], "money": br.get("money"), "off": False} and ex["max"] == 300 and sk["max"] == 100 and br["money"].startswith("¥") and sd.get("money") == "约 " + br["money"],
          "（十.2）面板外壳的 brief：今天额外调了几次（三处合起来）/ 上限（认它答应了什么 300 + 提醒那句 100（模型留空按 100），预览算在提醒那句里）/ 约 ¥x", (br, sd.get("money")))
    check(all(isinstance(x.get(k), str) for x in rows.values() for k in ("use", "today_text", "paused", "tokens_text", "d7_text", "after_cap"))
          and ex["use"] == "认它答应了什么" and ex["today_text"] == "3 / 300" and ex["tokens_text"] == "1.3万" and ex["d7_text"] == "13 次"
          and ex["after_cap"] == ex["after"] and sk["today_text"] == "3 / 100" and sk["tokens_text"].endswith("（含估算）"),
          "（十.2）每行外壳要的四列：用途、今天 次数 / 上限、今天 token（含估算的写上）、近 7 天次数；下面一行「到上限以后」",
          {k: ex.get(k) for k in ("use", "today_text", "tokens_text", "d7_text")})
    check(any("预览" in n for n in sd.get("notes") or []) and any("7.2" in n for n in sd.get("notes") or []), "表下面的小字：预览算在提醒那句的上限里、钱怎么折的", sd.get("notes"))
    sj = json.dumps(sd, ensure_ascii=False)
    check(not leaks(sj) and "交作业" not in sj and "等会提醒你" not in sj, "花费页只有数：没有原话、没有号码、没有名字", leaks(sj))
    check(sk["used"] == 3 and sk["calls"] == 2 and sk["own"] == 2, "到点那句：跟上限比的数含预览（3），自己名下调成了 2 次", (sk["used"], sk["calls"]))
    p.spend.st["trip"]["extract"] = {"n": 5, "until": now + 300}
    r = await spend(p)
    ex = {x["id"]: x for x in r["data"]["rows"]}["extract"]
    check(ex["trip_until"] == int(now + 300) and re.fullmatch(r"\d\d:\d\d", ex.get("trip_text") or "") and ex["paused"] == ex["trip_text"],
          "连续失败先停着：写明停到几点（插件时区的 HH:MM；外壳读 paused）", ex.get("trip_text"))
    p0, _, b0 = plugin({"basic": {"price_miss": 0, "price_hit": 0, "price_out": 0}, "extract": {"daily_max": 0}})
    put_day(p0, b0["t"], {"speak": (1, 0, 1200, 0, 30, 0)})
    r = await spend(p0)
    sd0 = r["data"]
    rows0 = {x["id"]: x for x in sd0["rows"]}
    check(sd0["priced"] is False and all(x["cost"] is None for x in rows0.values()) and "没填价格，只显示 token" in sd0["headline"] and "1230" in sd0["headline"],
          "价格三项都填 0：不折算，只显示 token（表上那一句也是）", sd0["headline"])
    check(rows0["extract"]["on"] is False and rows0["extract"]["max"] == 0 and rows0["speak"]["on"] is True and rows0["extract"]["today_text"].startswith("关")
          and sd0["brief"]["money"] == "" and sd0["money"] == "",
          "上限填了 0：这一行标成关（这一处不调模型）；没填价格：不写「约 ¥x」")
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
    check(list(B)[-3:] == keys and all(B[k]["type"] == "float" and B[k].get("condition") == {"show_advanced": True} and B[k].get("invisible") is True
                                         for k in keys),
          "三项都在 basic 组最后（老键位置不动）、float；不在配置页显示了（invisible，十.3），值照样生效", list(B)[-4:])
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
    check([r["cls"] for r in rows] == ["full", "future_task", "time", "check"] and next(r for r in rows if r["cls"] == "time")["n"] == 2
          and next(r for r in rows if r["cls"] == "time")["last_text"] == "今天 14:59", "reject_rows：按体检同一个顺序分类、数条数、写最近一次", rows)
    check(all(r["level"] in ("ok", "info", "warn") and r["why"] and r["fix"] for r in rows) and next(r for r in rows if r["cls"] == "full")["ref"] == "plugin:tasks.max_pending"
          and next(r for r in rows if r["cls"] == "full")["where"] == CHK.pwhere(SCHEMA, "tasks.max_pending") + "；" + CHK.pwhere(SCHEMA, "tasks.max_daily")
          and next(r for r in rows if r["cls"] == "full")["refs"] == ["plugin:tasks.max_pending", "plugin:tasks.max_daily"],
          "每类：级别、怎么回事、怎么办、去哪改（跟体检同一份；「已满」两项都写：同时挂几件、每天新加几件）")
    check(CHK.reject_rows([], DAY, BJ, SCHEMA) == [] and CHK.reject_rows(None) == [], "没有没记上的 → 空表")

    print("\n[7 页面（views/panel/index.html + 共用的 fishkit_panel.js）静态检查：统一做法十.2、四.3 / 四.4]")
    shell_p = d / "views" / "panel" / "fishkit_panel.js"
    SHELL = shell_p.read_text(encoding="utf-8") if shell_p.is_file() else ""
    BOTH = HTML + SHELL
    srcs = re.findall(r"<script\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']", HTML, re.I)
    check(srcs == ["fishkit_panel.js"] and SHELL, "index.html 只引同目录的 fishkit_panel.js（相对路径：两个版本都按带 token 的路径发页面）", srcs)
    master = d.parent / "_fishkit" / "panel_shell.js"
    if master.is_file():
        check(master.read_bytes() == shell_p.read_bytes(), "fishkit_panel.js 跟 _fishkit/panel_shell.js 逐字节一样（插件里不改它）")
    else:
        print("  [没测] 旁边没有 _fishkit 主副本（单独的插件仓库里正常）")
    check("AstrBotPluginView" in SHELL and "AstrBotPluginPage" in SHELL and all(f'apiGet("{e}"' in SHELL for e in ("state", "doctor", "spend"))
          and 'apiPost("action"' in SHELL, "外壳用两个版本都有的桥（AstrBotPluginView，别名 AstrBotPluginPage），state / doctor / spend / action 四个接口都用到")
    ext = re.findall(r"<(?:script|link|img|iframe|source|video|audio|embed|object)\b[^>]*\b(?:src|href|data)\s*=\s*[\"']?(?:https?:)?//[^\"'\s>]*", BOTH, re.I)
    check(not ext and not re.search(r"url\(\s*[\"']?(?:https?:)?//", BOTH, re.I) and not re.search(r"@import|<link\b", BOTH, re.I), "不引外网的脚本 / 样式 / 字体 / 图片", ext)
    urls = re.findall(r"https?://[^\s\"'<>）)]+", BOTH)
    check(all(u.startswith("https://github.com/Vegra85/") for u in urls), "页面里出现的网址只有作者自己的仓库", urls)
    check(not re.search(r"\b(?:localStorage|sessionStorage|indexedDB)\b|document\.cookie", BOTH),
          "不用浏览器存储（两版都放在 sandbox iframe 里，一碰就抛）：开关、点开了哪块都不存")
    check(not re.search(r"(?<![\w.$])(?:window\.)?(?:confirm|alert|prompt)\s*\(", BOTH),
          "不用浏览器自带的确认框（sandbox 没有 allow-modals：confirm() 直接返回 false）—— 用外壳在页面里画的确认框")
    check(not re.search(r"\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|navigator\.sendBeacon", BOTH), "只经过桥（apiGet / apiPost）跟后端说话，不自己发请求")
    check("FishPanel.mount(" in HTML and 'name: "说到做到"' in HTML and 'repo: "github.com/Vegra85/astrbot_plugin_fatfish_promise"' in HTML
          and re.search(r"poll:\s*15\b", HTML) and "isState" in HTML and "Array.isArray(d.pending)" in HTML,
          "index.html 调 FishPanel.mount：中文名、仓库地址、15 秒轮询、action 回的就是新 state")
    check(not re.search(r"data-tab=|哪里不对|>体检<|>花费<", HTML) and 'main: { title: "接下来要提醒的"' in HTML
          and all(f'key: "{k}"' in HTML for k in ("more", "holds", "promises", "paused", "rejects", "past")) and "debug:" in HTML,
          "（十.2）没有「体检 / 花费 / 哪里不对」页签；「最有用的那一块」= 接下来要提醒的；别的都是带数字的折叠块；排查用放最近发生的")
    check("MAIN_N = 3" in HTML and "AstrBot 自带的定时任务另有 " in HTML and "WebUI 左侧「未来任务」页" in HTML and "st.astrbot_cron" in HTML
          and "现在没有要到点去提醒的事" in HTML,
          "（十.7）最有用的那一块：最近 3 件（谁、几点、什么）+ 一行「AstrBot 自带的定时任务另有 N 件（在 WebUI 左侧「未来任务」页）」（读不到不显示）；空的时候一句话")
    check("接下来要提醒 " in HTML and "它现在醒着" in HTML and "stats:" in HTML, "状态块第二行：接下来要提醒几件、它现在醒着还是在睡")
    check("号码和群名默认打码；面板只给 AstrBot 管理员看" in SHELL and "正在显示完整号码和群名，截图前记得关" in SHELL and "显示完整号码" in SHELL
          and "秒前更新" in SHELL and "常见问题：README「常见问题」" in SHELL,
          "外壳：页脚那几句、黄条那句、顶栏「显示完整号码」开关和「x 秒前更新」")
    check('html[data-theme=\\"dark\\"]' in SHELL and "overflow-x:auto" in SHELL.replace(" ", ""), "颜色跟 html[data-theme=\"dark\"] 走；表格外面套横向滚动")
    check("visibilityState" in SHELL and re.search(r"FULL_SEC\s*=\s*5\s*\*\s*60", SHELL) and re.search(r"i\s*<\s*50", SHELL)
          and re.search(r"Math\.min\(20,\s*Math\.max\(10,", SHELL),
          "外壳：轮询夹到 10～20 秒、标签页不在前台时暂停、5 分钟自动关、等桥最多 5 秒（50 × 100 毫秒）")
    check(not re.search(r"\bv\d+\.\d+\.\d+", HTML) and "鱼力max · 说到做到" in HTML, "版本号不写死在页面里（顶栏从 state 读）；标题是中文名")
    ops = set(re.findall(r'\bop:\s*"(\w+)"', HTML))
    want = {"cancel", "done", "end_hold", "end_awake", "edit", "snooze", "pause", "resume", "preview", "risk_clear", "set_conf"}
    check(ops <= set(M.PANEL_OPS) and want <= ops and "test_clock" not in ops, "页面发的 op 都在后端白名单里（拨钟不在页面上）", sorted(ops ^ want))
    gets, posts = set(re.findall(r'apiGet\("(\w+)"', BOTH)), set(re.findall(r'apiPost\("(\w+)"', BOTH))
    check({"state", "doctor", "spend"} <= gets and posts == {"action"} and all(f'f"/{{PLUGIN_NAME}}/{ep}"' in MAIN_SRC for ep in {"state", "doctor", "spend", "action"}),
          "页面调的接口（state / doctor / spend 读、action 写）后端都注册了", (gets, posts))
    need = ("改时间", "推迟 ▾", "暂停 ", "暂停到…", "一直暂停（手动恢复）", "现在恢复", "预览这句", "标做完", "取消", "叫醒", "QQ 风控：主动发消息暂停到", "解除",
            "临时醒着", "最近没记上的", "说了去睡 / 少说的", "没说时间的答应", "做过的 / 没做成的 / 取消的", "算一下再确认", "ask: cancelAsk(",
            "P.menu(", "P.help(", "有人找了 ")
    check(all(k in HTML for k in need) and "让它回来" not in HTML,
          "本插件的按钮和几块（一行只留「推迟 ▾」「取消」，改时间 / 暂停 N 天 / 暂停到… / 预览 / 标做完收进「更多 ▾」；「叫醒」（不再叫「让它回来」）/ 风控解除 / "
          "临时醒着 / 没记上的……；块开头的说明收进「这是什么 ▸」）都在", [k for k in need if k not in HTML])
    check('plugin: "astrbot_plugin_fatfish_promise"' in HTML and "holds: {" in HTML and 'kind: "noted"' in HTML and "private: true" in HTML
          and "rows: function (st) { return (st.temp || {}).rows || []; }" in HTML and "SNOOZE = [[10, " in HTML
          and 'op: "set_conf", key: "basic.enabled", value: true' in HTML and 'op: "set_conf", key: "tasks.enable", value: true' in HTML
          and "riskPaused(" not in HTML[HTML.index("banner:"):HTML.index("holds: {")],
          "（十一）mount 带插件目录名（页脚复制直达地址）、「这一阵」块（先别认答应的事：所有群 / 见过的群 / 私聊；列表读 st.temp）；推迟给 10 分钟 / 1 小时 / 1 天；"
          "「开启…」关着时就地「打开」（白名单里的 set_conf）；风控暂停不在黄条里重复")
    check(not re.search(r"\d{6,}", BOTH), "页面里没有 6 位以上的连续数字")
    check(HTML.count("<script") == 2 and "</html>" in HTML.strip()[-10:], "两段 <script>：一段引外壳、一段内联的本插件部分")
    scripts = [b for a, b in re.findall(r"<script\b([^>]*)>(.*?)</script>", HTML, re.S | re.I) if "src=" not in a.lower() and b.strip()]
    check(len(scripts) == 1, "只有一段内联脚本（另一段是引外壳的 <script src>）", len(scripts))
    scripts.append(SHELL)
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
            check(not bad, f"内联脚本和外壳的语法没问题（{'node --check' if node else 'deno 解析'}）", bad)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ════════════════════════════ 8 统一做法十一：面板改配置、「这一阵」、体检的「去改」════════════════════════════
class SaveConf(dict):
    """假的 AstrBotConfig：save_config 记次数（面板改配置走它；两版都不重载插件）"""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.saves = 0

    def save_config(self, replace_config=None):
        self.saves += 1


def evs_of(p, kind=None):
    return [e for e in p.store.data.get("events") or [] if kind is None or e.get("kind") == kind]


async def section_ctl():
    print("\n[8 统一做法十一：面板改配置（set_conf / conf_ack：白名单、按 schema 校验、save_config 不重载、审计、被配置弹窗盖回去的提醒）、"
          "「这一阵」（先别认答应的事、暂停到某个点、推迟的撤销：设、撤销、到点恢复、重启还在）、体检每一条的「去改」]")
    print("  -- 面板改配置（白名单 CONF_PANEL）--")
    conf = SaveConf()
    p, ctx, box = plugin(conf, provs=[("cheap", "deepseek-chat")])
    n0 = len(evs_of(p))
    LOGS.clear()
    r = await act(p, op="set_conf", key="extract.daily_max", value=50)
    dd = r.get("data") or {}
    check(r["status"] == "ok" and conf["extract"]["daily_max"] == 50 and p.config is conf and conf.saves == 1 and p.runner.extract_daily() == 50
          and dd.get("msg", "").startswith("改好了：「认它答应了什么：每天最多调几次模型」300 → 50，马上生效（不用重载插件）。")
          and "别点保存" in dd.get("msg", "") and dd.get("undo") == {"op": "set_conf", "key": "extract.daily_max", "value": 300},
          "改每日上限：改的是插件手上那同一个配置对象、save_config 一次、马上生效（不用重载）；回执写原来是多少、带撤销、提醒别在开着的配置弹窗里点保存",
          (dd.get("msg"), dd.get("undo"), conf))
    new = [e["text"] for e in evs_of(p)[n0:]]
    check(new and new[-1] == "面板里改了配置「认它答应了什么：每天最多调几次模型」：300 → 50（save_config，不用重载插件）"
          and any("面板里改了配置「认它答应了什么：每天最多调几次模型」" in x for x in LOGS) and evs_of(p)[-1].get("audit"),
          "审计：「最近发生的」+ 一行日志写着改了哪一项、原来是多少", new)
    errs = [(await act(p, **b)).get("message") for b in (
        {"op": "set_conf", "key": "basic.groups", "value": ["7001"]}, {"op": "set_conf", "key": "basic.tz", "value": "UTC+8"},
        {"op": "set_conf", "key": "extract.daily_max", "value": 10 ** 6}, {"op": "set_conf", "key": "extract.provider_id", "value": "nope"},
        {"op": "set_conf", "key": "basic.enabled", "value": "off"}, {"op": "set_conf", "key": "tasks.max_pending", "value": 0},
        {"op": "set_conf", "key": "hold.enable", "value": False}, {"op": "conf_ack"})]
    check(errs == ["这一项不能在面板里改：去插件配置里改（插件卡片上的齿轮）"] * 2
          + ["要在 0～9999 之间", "找不到模型「nope」：刷新一下页面再选", "要选开或关", "要在 1～100 之间",
             "这一项不能在面板里改：去插件配置里改（插件卡片上的齿轮）", "要说是哪一项（key）"] and conf.saves == 1
          and "groups" not in (conf.get("basic") or {}) and "tz" not in (conf.get("basic") or {}),
          "白名单外的（群号名单、时区、没被体检指着的开关）不改；越界、找不到的模型、类型不对的不改、不写盘；conf_ack 不给 key：一句人话", errs)
    r = await act(p, op="set_conf", key="extract.provider_id", value="cheap")
    check(r["status"] == "ok" and conf["extract"]["provider_id"] == "cheap" and p.c("extract", "provider_id", "") == "cheap"
          and p.runner.extract_daily() == 50 and "不选（用默认） → cheap" in r["data"]["msg"],
          "选模型：只认 AstrBot 现有的模型 id；回执写「不选（用默认）→ cheap」", r["data"].get("msg"))
    r = await act(p, op="set_conf", key="basic.enabled", value=False)
    check(r["status"] == "ok" and r["data"]["enabled"] is False and not p.on() and conf.saves == 3, "关「开启 鱼力max · 说到做到」：马上生效（state.enabled 跟着变）")
    d = (await doctor(p, refresh=True))["data"]
    en = next((x for x in d["items"] if x["id"] == "plugin.switch"), {})
    go = en.get("go") or {}
    check(en.get("status") == "warn" and go.get("kind") == "conf" and go.get("key") == "basic.enabled" and go.get("value") is False
          and go.get("type") == "bool" and go.get("hash") == "/extension?open_config=astrbot_plugin_fatfish_promise"
          and "插件卡片上的齿轮 →「总开关和范围」→「开启 鱼力max · 说到做到」（先打开这一组的「显示高级项」）" == en.get("where"),
          "体检的「去改」：「开启」关着那一条带 kind=conf 的开关（面板就地打开），也给配置弹窗的直达地址（open_config）", en)
    r = await act(p, op="hold", kind="noted", scope="*", hours=1)
    check(r["status"] == "error" and r["message"].startswith("「开启 鱼力max · 说到做到」关着：设了也不生效"), "关着时「这一阵」不让设（设了也不生效）", r)
    r = await act(p, op="set_conf", key="basic.enabled", value=True)
    check(r["status"] == "ok" and p.on(), "再打开（撤销那一下就是这个 body）")
    conf["extract"]["daily_max"] = 300  # 配置弹窗先开着、后点了保存：整份旧值盖回去
    st = (await state(p))["data"]
    check([x["key"] for x in st["conf_overridden"]] == ["extract.daily_max"] and st["conf_overridden"][0]["want"] == 50
          and st["conf_overridden"][0]["now"] == 300,
          "被配置弹窗盖回去：state.conf_overridden 列出来（面板顶上挂一条「再改一次 / 知道了」）", st["conf_overridden"])
    r = await act(p, op="conf_ack", key="extract.daily_max")
    check(r["status"] == "ok" and r["data"]["conf_overridden"] == [], "「知道了」以后不再提示")
    allow = {k for k in M.CONF_PANEL}
    nodes = {k: CHK.conf_node(SCHEMA, k)[1] for k in allow}
    check(all(n and n.get("type") in ("bool", "int", "string") for n in nodes.values())
          and {k for k, n in nodes.items() if n.get("_special") == "select_provider"} == {"extract.provider_id", "tasks.speak_provider_id"}
          and all(n.get("type") != "list" and not n.get("invisible") for n in nodes.values()) and "basic.tz" not in allow and "basic.groups" not in allow,
          "（十一.3）白名单只有三类：两个选模型的项、体检指着的开关、上限这类数字（带范围）；没有名单、时区、看不见的项", sorted(allow))

    print("  -- 体检每一条有 ref 的都带「去改」（全新安装）--")
    q, qctx, qbox = plugin({})
    d = (await doctor(q, refresh=True))["data"]
    withref = [x for x in d["items"] if x.get("ref")]
    fx = {x["id"]: x for x in d["items"]}
    check(withref and all(x.get("go") for x in withref), f"体检每一条有 ref 的都带「去改」（{len(withref)} 条）",
          [x["id"] for x in withref if not x.get("go")])
    me, ms = fx.get("model.extract") or {}, fx.get("model.speak") or {}
    check(me.get("first") and ms.get("first") and [x["id"] for x in d["items"] if x.get("first")] == ["model.extract", "model.speak"]
          and me["go"]["kind"] == "conf" and me["go"]["special"] == "select_provider" and me["go"]["value"] == ""
          and ms["go"]["kind"] == "conf" and ms["go"]["key"] == "tasks.speak_provider_id"
          and any(m["id"] == "ds-chat" for m in d.get("models") or []),
          "全新安装：两条「新手先做」（给认它答应了什么、提醒那句各选个便宜的模型），面板里就地画选模型的下拉（doctor 带 models）",
          (me.get("go"), d.get("models")))
    ct = fx.get("astrbot.cron_tools") or {}
    check(ct.get("go", {}).get("kind") == "link" and ct["go"].get("hash") == "/config" and ct["go"].get("steps")
          and ct.get("where", "").startswith("配置文件 → AI → AstrBot 内置 AI → 能力 → 主动型能力 →「启用」；本插件这一项："),
          "AstrBot 的设置：kind=link（复制直达地址 + 落地以后点哪几下），位置是 WebUI 上真有的叫法（这一版的点法）", ct.get("go"))
    check(not [x for x in d["items"] if x["status"] in ("error", "warn")] and not leaks(json.dumps(d, ensure_ascii=False)),
          "全新安装：体检没有要处理 / 建议（是绿的）；里面没有测试号码、名字")

    print("  -- 「这一阵」：先别认答应的事（所有群 / 见过的群 / 私聊）--")
    p, ctx, box = plugin({})
    p.seen.saw(G1, "高三一班")
    st = (await state(p))["data"]
    seen = st.get("seen") or []
    check(seen and seen[0]["show"].startswith("群#") and seen[0]["name"] == "高三…" and "raw_id" not in seen[0] and not leaks(json.dumps(seen, ensure_ascii=False))
          and st.get("temp") == {"rows": [], "n": 0} and isinstance(st.get("at"), int),
          "state 带「这一阵」要的：见过的群（打码的编号 + 群名前两个字，只有 ref）、现在没有临时设置、服务器时间 at", (seen, st.get("temp")))
    stf = (await state(p, full=True))["data"]
    check(stf["seen"][0].get("raw_id") == G1, "开着「显示完整号码」：选群下拉带原号（只在那一次返回里）")
    LOGS.clear()
    r = await act(p, op="hold", kind="noted", scope=seen[0]["ref"], hours=2)
    dd = r.get("data") or {}
    rows = (dd.get("temp") or {}).get("rows") or []
    check(r["status"] == "ok" and dd.get("msg", "").startswith("好了：群#") and "先别认答应的事，到 " in dd["msg"] and "（2 小时）自己恢复。" in dd["msg"]
          and "已经记下的到点照发" in dd["msg"] and dd.get("undo") == {"op": "unhold", "id": f"noted|{seen[0]['ref']}"}
          and len(rows) == 1 and rows[0]["what"] == "先别认答应的事" and rows[0]["where"].startswith("群#") and 7100 < rows[0]["left"] <= 7200
          and rows[0]["undo"] == dd["undo"] and p._noted(G1, "group"),
          "这个群先别认 2 小时：设上、回执写到几点、带撤销、列进「现在临时生效的」（真的生效：_noted 认得）", (dd.get("msg"), rows))
    hl = [e["text"] for e in evs_of(p, "panel_hold")]
    check(hl and hl[-1].startswith("面板设了「群#") and "到 " in hl[-1] and "撤销" in hl[-1] and not leaks(json.dumps(hl, ensure_ascii=False))
          and any("面板设了「群#" in x for x in LOGS),
          "设：记一笔「最近发生的」+ 一行日志（打码，只有群的编号）", hl)
    r = await act(p, op="hold", kind="noted", scope="*", until="morning")
    r2 = await act(p, op="hold", kind="noted", scope="p", hours=1)
    st = (await state(p))["data"]
    check(r["status"] == "ok" and "所有群先别认答应的事，到明天 08:00" in r["data"]["msg"] and r2["status"] == "ok" and "私聊先别认答应的事" in r2["data"]["msg"]
          and st["temp"]["n"] == 3 and p._noted("napcat:GroupMessage:7002", "group") and p._noted(P_XC, "private"),
          "所有群到明早 8 点、私聊 1 小时：都设上（「所有群」管别的群、不管私聊；私聊单独一条）", (r["data"].get("msg"), r2["data"].get("msg")))
    d = (await doctor(p, refresh=True))["data"]
    t = next((x for x in d["items"] if x["id"] == "promise.temp"), {})
    check(t.get("status") == "info" and "3 条临时设置" in t.get("title", "") and t.get("go", {}).get("kind") == "link"
          and t["go"].get("hash") == "/plugin-view/astrbot_plugin_fatfish_promise/panel" and not d["summary"]["warn"],
          "体检多一条提示「这一阵有 3 条临时设置」（去改 = 面板），不亮状态条", t)
    errs = [(await act(p, **b)).get("message") for b in (
        {"op": "hold", "kind": "zz", "scope": "*", "hours": 1}, {"op": "hold", "kind": "noted", "scope": "*", "hours": "两小时"},
        {"op": "hold", "kind": "noted", "scope": "c:nopenopenope", "hours": 1}, {"op": "hold", "kind": "noted", "scope": "*"},
        {"op": "unhold", "id": "x"}, {"op": "unhold", "id": "pause:999"}, {"op": "unhold"})]
    check(errs == ["不认识的操作", "时长看不懂：写小时数（比如 2）", "页面过期了（认不出是哪个群）：刷新一下再选", "要选多久",
                   "认不出要撤销的是哪一条（页面过期了）：刷新一下再看", "认不出要撤销的是哪一条（页面过期了）：刷新一下再看",
                   "认不出要撤销的是哪一条（页面过期了）：刷新一下再看"],
          "看不懂的 kind / 时长 / 群 ref / id：error、一句人话（只认 ref，不收原号）", errs)
    r = await act(p, op="hold", kind="noted", scope="*", hours=999)
    check(r["status"] == "ok" and "按最长 72 小时截了" in r["data"]["msg"] and "换掉了原来那条" in r["data"]["msg"],
          "超过 72 小时：截了、照实说；同一个范围再设 = 换掉", r["data"].get("msg"))
    r = await act(p, op="unhold", id="noted|*")
    check(r["status"] == "ok" and r["data"]["msg"].startswith("撤销了：所有群先别认答应的事（原来到 ") and not p._noted("napcat:GroupMessage:7002", "group")
          and p._noted(G1, "group"),
          "撤销「所有群」那条：别的群马上恢复；这个群自己那条还在", r["data"].get("msg"))
    box["t"] = DAY + 3 * 3600
    st = (await state(p))["data"]
    check(not p._noted(G1, "group") and st["temp"]["n"] == 0 and any("到点了，恢复" in e["text"] for e in evs_of(p, "panel_hold")),
          "到点懒失效：过了 2 小时这个群那条没了、私聊那条也没了；「最近发生的」记着到点恢复", st["temp"])

    print("  -- 重复的提醒暂停到某个点（到点自己恢复）、推迟的撤销 --")
    p, ctx, box = plugin({})
    t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒阿木背单词", DAY + 3600, repeat="daily", now=DAY)
    t1, _ = p.table.add_task(G1, G1, "group", XC, "小橙", "提醒她交作业", DAY + 1800, now=DAY)
    due0 = float(t1["due"])
    r = await act(p, op="snooze", n=t1["n"], minutes=60)
    check(r["status"] == "ok" and r["data"].get("undo") == {"op": "unhold", "id": f"snooze:{t1['n']}"} and float(t1["due"]) == due0 + 3600,
          "推迟 1 小时：提示条里带「撤销」（unhold snooze:编号）", r["data"].get("undo"))
    r = await act(p, op="unhold", id=f"snooze:{t1['n']}")
    check(r["status"] == "ok" and float(t1["due"]) == due0 and "snooze_from" not in t1 and r["data"]["msg"].startswith(f"#{t1['n']} 撤销了推迟"),
          "撤销推迟：改回原来的时间", r["data"].get("msg"))
    r = await act(p, op="unhold", id=f"snooze:{t1['n']}")
    check(r["status"] == "error" and "已经不是刚才推迟的那个样子" in r["message"], "再撤一次：一句人话（已经改回去了）", r)
    r = await act(p, op="pause", n=t1["n"], days=1)
    check(r["status"] == "error" and "只有重复的提醒能暂停" in r["message"], "一次性的不能暂停（推迟或者取消）", r)
    errs = [(await act(p, op="pause", n=t["n"], **b)).get("message") for b in ({"days": 0}, {"days": 99}, {"days": "三"}, {"until": "明" * 41},
                                                                             {"until": "下个月第二个周五"})]
    check(all(errs) and errs[0].startswith("暂停几天：1～60") and errs[1].startswith("暂停几天") and errs[3].startswith("暂停到什么时候")
          and errs[4].startswith("没看懂这个时间") and t["status"] == "pending", "暂停几天 / 暂停到…看不懂、越界：一句人话，不改", errs)
    r = await act(p, op="pause", n=t["n"], days=3)
    dd = r.get("data") or {}
    rows = (dd.get("temp") or {}).get("rows") or []
    row = next((x for x in rows if x["id"] == f"pause:{t['n']}"), {})
    check(r["status"] == "ok" and t["status"] == "paused" and abs(float(t["pause_until"]) - (DAY + 3 * 86400)) < 1
          and dd.get("undo") == {"op": "unhold", "id": f"pause:{t['n']}"} and "到点自己恢复（中间那几次不补）" in dd.get("msg", "")
          and row.get("kind") == "pause" and "（还有 3 天）" in row.get("until_text", "") and row.get("undo") == dd["undo"] and row.get("by") == "面板"
          and dd["paused"][0].get("pause_until_text") and not leaks(json.dumps(rows, ensure_ascii=False)),
          "暂停 3 天：到点自己恢复；带撤销；列进「这一阵」（写「到 … （还有 3 天）」，打码）；「暂停了的」那块写着到几点", (dd.get("msg"), row))
    au = [e["text"] for e in evs_of(p) if e.get("op") == "pause"]
    check(au and "暂停到" in au[-1] and "到点自己恢复" in au[-1] and "阿*" in au[-1] and not leaks(au[-1]), "审计：暂停到几点（打码）", au)
    r = await act(p, op="pause", n=t["n"], until="下周一早上8点")
    pu = t["pause_until"]
    check(r["status"] == "ok" and r["data"].get("need_confirm") and str(r["data"].get("echo", "")).startswith("= ") and t["pause_until"] == pu,
          "暂停到…（写个时间）：第一步只回显「= 11-16 08:00」，不改", r["data"])
    r = await act(p, op="pause", n=t["n"], until="下周一早上8点", confirm=True)
    check(r["status"] == "ok" and t["status"] == "paused" and t["pause_until"] != pu and t["pause_until"] == r["data"]["result"]["until"],
          "带确认再来一次：改成暂停到那个点（已经暂停着的也能改到几点）", r["data"].get("msg"))
    r = await act(p, op="unhold", id=f"pause:{t['n']}")
    check(r["status"] == "ok" and t["status"] == "pending" and "pause_until" not in t and r["data"]["msg"].startswith(f"#{t['n']} 撤销了暂停"),
          "撤销暂停：马上恢复，接着排下一次", r["data"].get("msg"))
    r = await act(p, op="unhold", id=f"pause:{t['n']}")
    check(r["status"] == "error" and "已经没在暂停了" in r["message"], "再撤一次：一句人话", r)
    await act(p, op="pause", n=t["n"], days=1)
    await act(p, op="cancel", n=t1["n"])
    box["t"] = DAY + 86400 + 120
    await p.runner.round()
    ev = [e["text"] for e in evs_of(p, "resume")]
    check(t["status"] == "pending" and "pause_until" not in t and float(t["due"]) > box["t"] and ev and "暂停到点了，自己恢复" in ev[-1],
          "到点自己恢复（后台那一圈）：接着排下一次（中间过掉的不补），「最近发生的」记一笔", (t.get("status"), ev[-1:]))

    print("  -- 新建一个插件实例读同一个数据目录（重启 / 重载）：「这一阵」还在 --")
    real = M.StarTools
    dd_ = TMP / "ctl_restart"
    dd_.mkdir(parents=True, exist_ok=True)
    M.StarTools = types.SimpleNamespace(get_data_dir=lambda name: dd_)
    try:
        p, ctx, box = plugin({})
        t, _ = p.table.add_task(G1, G1, "group", AMU, "阿木", "提醒阿木背单词", DAY + 3600, repeat="daily", now=DAY)
        await act(p, op="pause", n=t["n"], days=2)
        await act(p, op="hold", kind="noted", scope="*", hours=3)
        p.save(force=True)
        p2 = M.FatfishPromise(Ctx(), {})
        p2.clock = lambda: DAY + 60
        t2 = p2.table.find(t["n"])
        st2 = (await state(p2))["data"]
        check(t2 and t2["status"] == "paused" and abs(float(t2["pause_until"]) - (DAY + 2 * 86400)) < 1 and p2._noted(G1, "group", DAY + 60)
              and st2["temp"]["n"] == 2,
              "（十一.8）重启以后：暂停到某个点的那件、先别认答应的事那条都还在（存在 promise.json 里）", st2.get("temp"))
        check(p2._noted(G1, "group", DAY + 3 * 3600 + 1) is None, "过了 3 小时：先别认那条到点没了（存的是绝对时间，重启照算）")
    finally:
        M.StarTools = real


async def _all():
    await main()
    await section_ctl()


asyncio.run(_all())
shutil.rmtree(TMP, ignore_errors=True)
ok = sum(1 for c_, _ in RES if c_)
bad = [m for c_, m in RES if not c_]
print("\n" + "=" * 50 + f"\n  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
for m in bad:
    print("    -", m)
sys.exit(1 if bad else 0)
