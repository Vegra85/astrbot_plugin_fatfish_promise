#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""e2e 共用的假宿主（只给 tests/e2e_*.py 用；名字故意不以 e2e 开头 —— CI 只跑 tests/e2e*.py，这个文件自己不跑）。
  FakeModel  假模型（OpenAI 兼容）：按请求的种类（抽取 / 到点那句 / 定时任务唤醒 / 认 AI / 聊天）交给测试脚本给的 route 回话；
             能回工具调用（future_task / send_message_to_user）、带思考（reasoning_content）、报错（500）、故意慢、流式（SSE）；
             另有假的 TTS（/v1/audio/speech：AstrBot 自带的「OpenAI TTS」接它，记下要念的字、回一小段静音 WAV）
  FakeQQ     假 QQ 端（假 NapCat 反向 WebSocket）：群身份（sender.role / 名片）、群名、合并转发（send_group_forward_msg）、
             拒收（retcode 1400）、风控（retcode 1200 + EventChecker）；每条记下有哪几种段（text / at / record / image …）；
             等回复按收到的第几条认（不靠钟：WSL 的钟会往回跳）
  Host       起停真 AstrBot（临时目录、随机端口、ASTRBOT_ROOT 指到临时目录）、面板接口（state / doctor / spend / action）、
             AstrBot 自己的接口（插件配置、会话管理、人格、定时任务）
号码只用编的（5 位以内）、名字只用编的；只连本机（假模型、假 QQ、AstrBot 面板都在 127.0.0.1），不连外网。
等待（等回复、等状态）都乘 E2E_SLOW（统一做法五.2：机器忙时设 2，CI 固定 2）
"""

import asyncio
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import aiohttp
import jwt
import websockets
from aiohttp import web

try:  # 统一做法五.2：机器忙（好几个 e2e 一起跑）时等回复、等超时都乘它（CI 设 2）
    SLOW = max(1.0, float(os.environ.get("E2E_SLOW") or 1))
except ValueError:
    SLOW = 1.0
SECRET = "e2e-secret-0123456789abcdef0123456789"
BJ = 8 * 3600  # 北京时间（AstrBot 默认时区 Asia/Shanghai，插件 basic.tz 留空 = 跟它）


def plugin_src():
    """第一个位置参数是插件目录（默认上一层）"""
    a = next((x for x in sys.argv[1:] if not x.startswith("--")), None)
    return Path(a if a else Path(__file__).resolve().parent.parent).resolve()


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def astrbot_cmd():
    """统一做法五.2：先找跟这个 python 在同一个目录的（venv 里的那个），没有再找 PATH"""
    nxt = Path(sys.executable).parent / "astrbot"
    return str(nxt) if nxt.exists() else (shutil.which("astrbot") or str(nxt))


def bj_epoch(day_offset, hh, mm=0, ss=0, base=None):
    """北京时间「今天 + day_offset 天 hh:mm:ss」的时间戳（base：拿哪个时刻算「今天」，默认现在）"""
    t = time.time() if base is None else float(base)
    day0 = (int(t + BJ) // 86400) * 86400 - BJ  # 北京时间今天 0 点
    return day0 + day_offset * 86400 + hh * 3600 + mm * 60 + ss


def bj_hm(ts):
    g = time.gmtime(float(ts) + BJ)
    return f"{g.tm_mon:02d}-{g.tm_mday:02d} {g.tm_hour:02d}:{g.tm_min:02d}"


_LOG_LINE = re.compile(r"^\[\d{2}:\d{2}:\d{2}")


def real_tracebacks(text, expected=()):
    """日志里的 Traceback。不算的两种：AstrBot 自带「主动回复」被插件拦下时它自己打的那段 GeneratorExit（认 AI 的 e2e 里一样）；
    测试故意让假模型报错、AstrBot 自己把那个异常打出来的（expected：那个异常行里会有的字，比如「Error code: 500 - 假模型的报错原文」，
    只看这一段 Traceback 自己的最后几行，不看后面别的日志）"""
    out = []
    for chunk in text.split("Traceback (most recent call last):")[1:]:
        head = chunk[:1500]
        if "GeneratorExit" in head and "主动回复失败" in head:
            continue
        body = []
        for line in chunk.splitlines()[1:]:
            if _LOG_LINE.match(line):
                break
            body.append(line)
        tail = "\n".join(x for x in body if x.strip())[-600:]
        if expected and any(m in tail for m in expected):
            continue
        out.append(chunk[:1200])
    return out


def boot_runs(lines, tag="[说到做到] "):
    """本插件的日志行 → 每次开机（「vX 已启用」那行起）写的体检行 [[行, …], …]（去掉行首到 tag 为止）"""
    runs, cur = [], None
    for x in lines:
        if tag in x and "已启用" in x and re.search(r"\] v\d+\.\d+\.\d+ 已启用", x):
            cur = []
            runs.append(cur)
            continue
        if cur is not None and f"{tag}体检" in x:
            cur.append(x.split(tag, 1)[1])
    return runs


def boot_ok(runs):
    """开机体检只写问题行（要处理 / 建议，一条一行、同一次开机里不重复；v0.3.0 起提示不写成行）+ 每遍一行汇总 → (行不行, 说明)。
    汇总行是 fishkit.check_log 的「体检（开机）：…」「体检（平台加载完）：…」"""
    bad = []
    for i, r in enumerate(runs):
        summ = [x for x in r if x.startswith(("体检：", "体检（"))]
        probs = [x for x in r if not x.startswith(("体检：", "体检（"))]
        if not summ:
            bad.append(f"第 {i + 1} 次开机没有汇总行")
        if any(not x.startswith(("体检【要处理】", "体检【建议】")) for x in probs):
            bad.append(f"第 {i + 1} 次开机有不是问题的行")
        if len(probs) != len(set(probs)):
            bad.append(f"第 {i + 1} 次开机同一条写了两遍")
    return bool(runs) and not bad, bad


class Results:
    def __init__(self):
        self.res = []

    def check(self, cond, msg, why=""):
        self.res.append((bool(cond), msg))
        print(("  [过]   " if cond else "  [没过] ") + msg + ("" if cond or not why else f"\n           {str(why)[:900]}"), flush=True)
        return bool(cond)

    def bad(self):
        return [m for c, m in self.res if not c]

    def finish(self, root, keep=False):
        ok = sum(1 for c, _ in self.res if c)
        bad = self.bad()
        print("\n" + "=" * 60)
        print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
        for m in bad:
            print("    -", m)
        print("=" * 60)
        if keep or bad:
            print("AstrBot 目录留着：", root)
        else:
            shutil.rmtree(root, ignore_errors=True)
        return 1 if bad else 0


class Leaks:
    """隐私守护要搜的测试号码 / 名字 / 群名（统一做法一.2）"""

    def __init__(self, ids, names):
        self.ids = [int(x) for x in ids]
        self.names = [str(n) for n in names if n]

    def __call__(self, text):
        s = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
        return [str(x) for x in self.ids if re.search(rf"(?<!\d){x}(?!\d)", s)] + [n for n in self.names if n in s]


# ───────────── 假模型 ─────────────
def _texts(content):
    if isinstance(content, str):
        return [content]
    out = []
    for p in content or []:
        if isinstance(p, dict) and p.get("type") == "text":
            out.append(str(p.get("text") or ""))
    return out


def silent_wav(ms=200, rate=8000):
    """一小段静音 WAV（16 位单声道）：真的 WAV 头，AstrBot 4.30 发语音前认得出是 wav、不用 ffmpeg 转"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * (rate * ms // 1000))
    return buf.getvalue()


class FakeModel:
    """route(req) → 回什么：字符串（照回）或 dict ——
      {"text": ...}；{"tool": 工具名, "args": {...}}（回一次工具调用）；{"status": 500, "body": ...}（报错）；
      另可带 "delay": 秒（故意慢，乘 E2E_SLOW）、"reasoning": 思考的字（reasoning_content）。
    req：{"kind": extract / judge / speak / cron / chat, "sys", "last", "user", "msgs", "history", "tools", "stream", "after_tool"}；
    每次请求都记在 calls[种类] 里（报错的也记，带 "status"）；假 TTS 念过的字记在 calls["tts"]（{"input", "voice", "model"}）"""

    def __init__(self, route):
        self.route = route
        self.calls = {k: [] for k in ("chat", "extract", "speak", "cron", "judge", "tts")}
        self.port = free_port()
        self.runner = None
        self.n = 0

    async def start(self):
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self.handle)
        app.router.add_get("/v1/models", self.models)
        app.router.add_post("/v1/audio/speech", self.speech)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port).start()

    def tts_provider(self, pid="fake_tts"):
        """AstrBot 配置里的一条 TTS 提供商（自带的「OpenAI TTS(API)」那种，接到这台假模型的 /v1/audio/speech）"""
        return {"id": pid, "type": "openai_tts_api", "provider": "openai", "provider_type": "text_to_speech", "enable": True,
                "api_key": "sk-fake", "api_base": f"http://127.0.0.1:{self.port}/v1", "model": "tts-1",
                "openai-tts-voice": "alloy", "timeout": "20", "proxy": ""}

    async def speech(self, request):
        """假 TTS（OpenAI 兼容）：记下要念的字，回一小段静音 WAV"""
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        self.calls["tts"].append({"input": str(body.get("input") or ""), "voice": body.get("voice"), "model": body.get("model"),
                                  "t": time.monotonic()})
        return web.Response(body=silent_wav(), content_type="audio/wav")

    async def stop(self):
        if self.runner is not None:
            await self.runner.cleanup()

    @staticmethod
    async def models(request):
        return web.json_response({"object": "list", "data": [{"id": "fake-model", "object": "model"}]})

    @staticmethod
    def parse(body):
        msgs = body.get("messages") or []
        sysmsg = " ".join(" ".join(_texts(m.get("content"))) for m in msgs if m.get("role") == "system")
        last = msgs[-1] if msgs else {}
        last_all = "\n".join(_texts(last.get("content")))
        users = [m for m in msgs if m.get("role") == "user"]
        uparts = _texts(users[-1].get("content")) if users else []
        everything = "\n".join("\n".join(_texts(m.get("content"))) for m in msgs)
        if "你是记录员" in sysmsg:
            kind = "extract"
        elif "分辨：群里某个账号是不是" in sysmsg:
            kind = "judge"
        elif "CRON JOB CONTEXT" in "\n".join(uparts):
            # 定时任务唤醒的那一轮：只看这一轮的用户消息（4.30 会把定时任务那段提示存进聊天记录，之后的正常聊天历史里也有它）
            kind = "cron"
        elif "现在到点了" in last_all:
            kind = "speak"
        else:
            kind = "chat"
        tools = [((t.get("function") or {}).get("name") or "") for t in body.get("tools") or [] if isinstance(t, dict)]
        return {"kind": kind, "sys": sysmsg, "last": last_all, "user": uparts[0] if uparts else "",
                "user_all": "\n".join(uparts), "msgs": msgs, "history": json.dumps(msgs[:-1], ensure_ascii=False),
                "everything": everything, "tools": tools, "stream": bool(body.get("stream")),
                "after_tool": last.get("role") == "tool", "model": body.get("model", "fake"), "t": time.monotonic()}

    async def handle(self, request):
        body = await request.json()
        req = self.parse(body)
        try:
            spec = self.route(req)
        except Exception as e:  # noqa: BLE001  测试脚本自己写错了：回一句看得出来的
            spec = {"text": f"route 出错：{e!r}"}
        spec = {"text": spec} if isinstance(spec, str) else dict(spec or {"text": ""})
        req["spec"] = spec
        self.calls[req["kind"]].append(req)
        if spec.get("delay"):
            await asyncio.sleep(float(spec["delay"]) * SLOW)
        if spec.get("status"):
            req["status"] = int(spec["status"])
            err = {"error": {"message": str(spec.get("body") or "fake model down"), "type": "server_error", "code": "fake"}}
            return web.json_response(err, status=int(spec["status"]))
        self.n += 1
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        if spec.get("tool"):
            msg = {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"call_{self.n}", "type": "function",
                "function": {"name": spec["tool"], "arguments": json.dumps(spec.get("args") or {}, ensure_ascii=False)}}]}
            finish = "tool_calls"
        else:
            msg = {"role": "assistant", "content": str(spec.get("text") or "")}
            finish = "stop"
        if spec.get("reasoning"):
            msg["reasoning_content"] = str(spec["reasoning"])
        if req["stream"]:
            return await self._stream(request, req, msg, finish, usage)
        return web.json_response({
            "id": f"x{self.n}", "object": "chat.completion", "created": int(time.time()), "model": req["model"],
            "choices": [{"index": 0, "message": msg, "finish_reason": finish}], "usage": usage,
        })

    async def _stream(self, request, req, msg, finish, usage):
        """流式（SSE）：字分两段发，最后一块带 finish_reason 和用量"""
        resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
        await resp.prepare(request)

        def chunk(delta, fin=None, use=None):
            d = {"id": f"x{self.n}", "object": "chat.completion.chunk", "created": int(time.time()), "model": req["model"],
                 "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}
            if use:
                d["usage"] = use
            return ("data: " + json.dumps(d, ensure_ascii=False) + "\n\n").encode("utf-8")

        if msg.get("tool_calls"):
            tc = dict(msg["tool_calls"][0], index=0)
            await resp.write(chunk({"role": "assistant", "content": None, "tool_calls": [tc]}))
        else:
            text = msg.get("content") or ""
            half = max(1, len(text) // 2)
            if msg.get("reasoning_content"):
                await resp.write(chunk({"role": "assistant", "reasoning_content": msg["reasoning_content"]}))
            await resp.write(chunk({"role": "assistant", "content": text[:half]}))
            await asyncio.sleep(0.05)
            await resp.write(chunk({"content": text[half:]}))
        await resp.write(chunk({}, finish, usage))
        await resp.write(b"data: [DONE]\n\n")
        await resp.write_eof()
        return resp


# ───────────── 假 QQ 端（NapCat 反向 WebSocket） ─────────────
RISK_MSG = 'EventChecker Failed: NTEvent serviceAndMethod:NodeIKernelMsgService/sendMsg ListenerName:NodeIKernelMsgListener/onMsgInfoListUpdate EventRet: {"result":-1}'


class FakeQQ:
    def __init__(self, self_id, ws_port, names, group_names=None):
        self.self_id = int(self_id)
        self.ws_port = ws_port
        self.ws = None
        self.mid = 1000
        self.sent = []  # {"gid", "uid", "text", "at", "forward", "kinds", "t"}（kinds：这条里有哪几种段，如 text / at / record / image）
        self.store = {}
        self.names = dict(names)
        self.group_names = dict(group_names or {})
        self.new_sent = asyncio.Event()
        self.muted = {}  # 群 → 机器人被禁言到几点
        self.fail = {}  # 群 → "refuse"（retcode 1400 服务器繁忙）/ "risk"（retcode 1200 + EventChecker：QQ 风控）
        self.send_tries = []  # (群, 时间, 结果)：机器人试着往群里发的每一次
        self.roles = {}  # (群, 人) → owner / admin / member（get_group_member_info 回的）

    async def connect(self):
        for _ in range(int(120 * SLOW)):
            try:
                self.ws = await websockets.connect(
                    f"ws://127.0.0.1:{self.ws_port}/ws/", additional_headers={"X-Self-ID": str(self.self_id), "X-Client-Role": "Universal"}
                )
                break
            except Exception:
                await asyncio.sleep(0.5)
        if not self.ws:
            raise RuntimeError("连不上 AstrBot 的反向 WebSocket")
        asyncio.create_task(self.loop())
        await self.ws.send(json.dumps({"post_type": "meta_event", "meta_event_type": "lifecycle", "sub_type": "connect",
                                       "self_id": self.self_id, "time": int(time.time())}))

    async def close(self):
        try:
            await self.ws.close()
        except Exception:
            pass

    @staticmethod
    def _seg_text(segs):
        return "".join((s.get("data") or {}).get("text", "") for s in segs if isinstance(s, dict) and s.get("type") == "text")

    def _record(self, gid, uid, segs, forward=False):
        self.mid += 1
        if forward:  # 合并转发：每个节点里的字拼起来
            text = "".join(self._seg_text((n.get("data") or {}).get("content") or []) for n in segs if isinstance(n, dict))
            ats = []
            kinds = ["node"]
        else:
            text = self._seg_text(segs)
            ats = [str((s.get("data") or {}).get("qq")) for s in segs if isinstance(s, dict) and s.get("type") == "at"]
            kinds = sorted({str(s.get("type")) for s in segs if isinstance(s, dict) and s.get("type")})
        self.sent.append({"gid": int(gid or 0), "uid": int(uid or 0), "text": text, "at": ats, "forward": forward, "kinds": kinds,
                          "t": time.time()})
        self.store[self.mid] = {"message_id": self.mid, "message_type": "group" if gid else "private", "group_id": gid,
                                "sender": {"user_id": self.self_id, "nickname": self.names.get(self.self_id, "")}, "user_id": self.self_id,
                                "self_id": self.self_id, "time": int(time.time()), "message": segs}
        self.new_sent.set()
        return {"message_id": self.mid}

    async def _reply(self, echo, data=None, fail=None):
        if fail is None:
            await self.ws.send(json.dumps({"status": "ok", "retcode": 0, "data": data if data is not None else {}, "echo": echo}))
        else:
            code, msg = fail
            await self.ws.send(json.dumps({"status": "failed", "retcode": code, "data": None, "msg": msg, "wording": msg, "echo": echo}))

    async def loop(self):
        try:
            async for raw in self.ws:
                try:
                    d = json.loads(raw)
                except Exception:
                    continue
                if "action" not in d:
                    continue
                act, p, echo = d["action"], d.get("params") or {}, d.get("echo")
                gid_ = int(p.get("group_id") or 0)
                sending = act in ("send_group_msg", "send_msg", "send_group_forward_msg") and gid_
                if sending:
                    mode = self.fail.get(gid_)
                    if self.muted.get(gid_, 0) > time.time():
                        self.send_tries.append((gid_, time.time(), "muted"))
                        await self._reply(echo, fail=(1400, "机器人被禁言了"))
                        continue
                    if mode == "risk":
                        self.send_tries.append((gid_, time.time(), "risk"))
                        await self._reply(echo, fail=(1200, RISK_MSG))
                        continue
                    if mode == "refuse":
                        self.send_tries.append((gid_, time.time(), "refuse"))
                        await self._reply(echo, fail=(1400, "服务器繁忙"))
                        continue
                    self.send_tries.append((gid_, time.time(), "ok"))
                data = {}
                if act in ("send_group_msg", "send_private_msg", "send_msg"):
                    msg = p.get("message")
                    segs = msg if isinstance(msg, list) else [{"type": "text", "data": {"text": str(msg)}}]
                    data = self._record(gid_, p.get("user_id"), segs)
                elif act in ("send_group_forward_msg", "send_private_forward_msg"):
                    data = dict(self._record(gid_, p.get("user_id"), p.get("messages") or [], forward=True), forward_id=f"fw{self.mid}")
                elif act == "get_group_member_info":
                    uid = int(p.get("user_id") or 0)
                    data = {"user_id": uid, "group_id": gid_, "nickname": self.names.get(uid, str(uid)), "card": self.names.get(uid, ""),
                            "role": self.roles.get((gid_, uid), "member")}
                    if uid == self.self_id and gid_ in self.muted:
                        data["shut_up_timestamp"] = int(self.muted[gid_])
                elif act == "get_group_info":
                    data = {"group_id": gid_, "group_name": self.group_names.get(gid_, ""), "member_count": 8, "max_member_count": 200}
                elif act == "get_group_list":
                    data = [{"group_id": g, "group_name": n, "member_count": 8} for g, n in self.group_names.items()]
                elif act == "get_friend_list":
                    data = [{"user_id": u, "nickname": n} for u, n in self.names.items() if u != self.self_id]
                elif act == "get_stranger_info":
                    uid = int(p.get("user_id") or 0)
                    data = {"user_id": uid, "nickname": self.names.get(uid, str(uid))}
                elif act == "get_msg":
                    data = self.store.get(int(p.get("message_id") or 0)) or {}
                elif act == "get_login_info":
                    data = {"user_id": self.self_id, "nickname": self.names.get(self.self_id, "")}
                elif act == "get_version_info":
                    data = {"app_name": "fake-napcat", "app_version": "0.0.1", "protocol_version": "v11"}
                await self._reply(echo, data)
        except Exception:
            pass

    async def say(self, gid, uid, text, at_bot=False, role=None, card=None):
        """群里说一句。role：QQ 给的群身份（owner / admin / member，默认 member）；card：群名片（默认跟名字一样 —— 冒充时填「群主」）"""
        self.mid += 1
        segs = []
        if at_bot:
            segs.append({"type": "at", "data": {"qq": str(self.self_id)}})
            segs.append({"type": "text", "data": {"text": " " + text}})
        else:
            segs.append({"type": "text", "data": {"text": text}})
        role = role or self.roles.get((int(gid), int(uid)), "member")
        ev = {
            "post_type": "message", "message_type": "group", "sub_type": "normal", "message_id": self.mid, "group_id": gid,
            "group_name": self.group_names.get(int(gid), ""),
            "user_id": uid, "self_id": self.self_id, "time": int(time.time()), "message": segs, "raw_message": text, "font": 0,
            "sender": {"user_id": uid, "nickname": self.names.get(uid, str(uid)),
                       "card": self.names.get(uid, "") if card is None else card, "role": role},
        }
        self.store[self.mid] = dict(ev)
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return self.mid

    async def say_private(self, uid, text):
        self.mid += 1
        ev = {
            "post_type": "message", "message_type": "private", "sub_type": "friend", "message_id": self.mid, "user_id": uid,
            "self_id": self.self_id, "time": int(time.time()), "message": [{"type": "text", "data": {"text": text}}], "raw_message": text,
            "font": 0, "sender": {"user_id": uid, "nickname": self.names.get(uid, str(uid))},
        }
        await self.ws.send(json.dumps(ev, ensure_ascii=False))

    def mark(self):
        """现在收到了几条（等回复按「这以后收到的」认，不靠钟）"""
        return len(self.sent)

    async def wait(self, pred, since, timeout=8.0):
        """since：mark() 给的序号 —— 只看那以后收到的；timeout 乘 E2E_SLOW"""
        end = time.monotonic() + timeout * SLOW
        while time.monotonic() < end:
            got = [s for s in self.sent[since:] if pred(s)]
            if got:
                return got
            self.new_sent.clear()
            try:
                await asyncio.wait_for(self.new_sent.wait(), max(0.05, end - time.monotonic()))
            except asyncio.TimeoutError:
                pass
        return []

    async def ask(self, gid, uid, text, at_bot=True, timeout=8.0, role=None, card=None):
        t0 = self.mark()
        await self.say(gid, uid, text, at_bot, role=role, card=card)
        return await self.wait(lambda s: s["gid"] == gid, t0, timeout)

    async def ask_private(self, uid, text, timeout=8.0):
        t0 = self.mark()
        await self.say_private(uid, text)
        return await self.wait(lambda s: s["gid"] == 0 and s["uid"] == uid, t0, timeout)

    def since(self, i, gid=None):
        return [s for s in self.sent[i:] if gid is None or s["gid"] == gid]


# ───────────── 真 AstrBot ─────────────
class Host:
    def __init__(self, src, model, tag, self_id, admins=(), test_env=None):
        self.src = Path(src)
        self.pname = self.src.name
        self.model = model
        self.root = Path(tempfile.mkdtemp(prefix=f"astrbot-e2e-{tag}-"))
        self.ws_port, self.dash_port = free_port(), free_port()
        self.self_id = self_id
        self.admins = [str(a) for a in admins]
        self.astrbot = astrbot_cmd()
        self.proc = None
        self.log = None
        self.http = None
        self.env = dict(os.environ, ASTRBOT_ROOT=str(self.root), DASHBOARD_PORT=str(self.dash_port), PYTHONUNBUFFERED="1",
                        PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", ""), **(test_env or {}))
        token = jwt.encode({"username": "astrbot", "exp": int(time.time()) + 6 * 3600}, SECRET, algorithm="HS256")
        self.hdr = {"Authorization": f"Bearer {token}"}
        self.api = f"http://127.0.0.1:{self.dash_port}/api/v1/plugins/extensions/{self.pname}"
        self.base = f"http://127.0.0.1:{self.dash_port}"

    @property
    def cfg_path(self):
        return self.root / "data" / "cmd_config.json"

    @property
    def data_dir(self):
        return self.root / "data" / "plugin_data" / self.pname

    def foreign_plugin_data(self):
        """（11-29 v0.2.1，插件市场规则：插件只写自己的 data/plugin_data/<插件名>/）临时 AstrBot 的 data/plugin_data 下
        不是哪个装着的插件（data/plugins 里的目录名）自己那个目录的东西 → [名字]，比如老版本建的共用盐目录 fatfish_common"""
        pd = self.root / "data" / "plugin_data"
        if not pd.is_dir():
            return []
        plugins = self.root / "data" / "plugins"
        ok = {self.pname} | ({x.name for x in plugins.iterdir() if x.is_dir()} if plugins.is_dir() else set())
        return sorted(x.name for x in pd.iterdir() if not (x.is_dir() and x.name in ok))

    def setup(self, patch=None, plugin_conf=None):
        """astrbot init、拷插件（不带 tests）、写好 AstrBot 配置（假 QQ、假模型、管理员、面板端口）；patch(cfg) 再改几项；
        plugin_conf：插件配置文件先写好（{分组: {键: 值}}，没写的 AstrBot 补默认值）"""
        subprocess.run([self.astrbot, "init", "-y"], cwd=self.root, env=self.env, check=True, capture_output=True)
        ign = shutil.ignore_patterns("__pycache__", "*.pyc", ".git", "tests")
        shutil.copytree(self.src, self.root / "data" / "plugins" / self.pname, ignore=ign)
        code = f"from astrbot.core.config.astrbot_config import AstrBotConfig;AstrBotConfig(config_path=r'{self.cfg_path}')"
        subprocess.run([sys.executable, "-c", code], cwd=self.root, env=self.env, check=True, capture_output=True)
        cfg = json.loads(self.cfg_path.read_text(encoding="utf-8-sig"))
        cfg["platform"] = [{"id": "napcat", "type": "aiocqhttp", "enable": True, "ws_reverse_host": "127.0.0.1",
                            "ws_reverse_port": self.ws_port, "ws_reverse_token": ""}]
        cfg["provider"] = [{"id": "fake", "type": "openai_chat_completion", "provider_type": "chat_completion", "enable": True,
                            "key": ["sk-fake"], "api_base": f"http://127.0.0.1:{self.model.port}/v1", "model": "fake-model", "timeout": 30}]
        cfg["admins_id"] = list(self.admins)
        cfg["platform_settings"]["rate_limit"]["count"] = 1000
        cfg.setdefault("dashboard", {})["port"] = self.dash_port
        cfg["dashboard"]["host"] = "127.0.0.1"
        cfg["dashboard"]["jwt_secret"] = SECRET
        if patch:
            patch(cfg)
        self.cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        if plugin_conf:
            p = self.root / "data" / "config" / f"{self.pname}_config.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(plugin_conf, ensure_ascii=False, indent=2), encoding="utf-8")

    def patch_cfg(self, patch):
        cfg = json.loads(self.cfg_path.read_text(encoding="utf-8-sig"))
        patch(cfg)
        self.cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    def start(self, env=None):
        if self.log is None:
            self.log = open(self.root / "astrbot_stdout.log", "a", encoding="utf-8")
        self.proc = subprocess.Popen([self.astrbot, "run"], cwd=self.root, env=dict(self.env, **(env or {})), stdout=self.log,
                                     stderr=subprocess.STDOUT)
        if self.http is None:
            self.http = aiohttp.ClientSession()

    def stop(self):
        if self.proc is None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(20)
        except Exception:
            self.proc.kill()
        self.proc = None

    async def close(self):
        self.stop()
        if self.http is not None:
            await self.http.close()
        if self.log is not None:
            self.log.close()

    def log_text(self):
        return (self.root / "astrbot_stdout.log").read_text(encoding="utf-8", errors="replace")

    def plugin_lines(self, text=None):
        """本插件（和它带的 fishkit）自己打的日志行：AstrBot 给插件的 logger 在行首写 [插件名]；AstrBot 自己的行是 [Core]"""
        tag = f"] [{self.pname}] ["
        return [x for x in (self.log_text() if text is None else text).splitlines() if tag in x]

    # ── HTTP ──
    async def req(self, method, url, params=None, body=None, auth=True, tries=3):
        """→ (状态码, JSON / None)"""
        last = (0, None)
        for _ in range(tries):
            try:
                async with self.http.request(method, url if url.startswith("http") else self.base + url, params=params, json=body,
                                             headers=self.hdr if auth else None) as r:
                    try:
                        return r.status, await r.json(content_type=None)
                    except Exception:
                        return r.status, None
            except Exception as e:  # noqa: BLE001
                last = (0, repr(e))
                await asyncio.sleep(1)
        return last

    async def state(self, full=True):
        """面板 state：默认打码；这里按原号找人，带 full=1（隐私守护那一次不带）"""
        _, d = await self.req("GET", f"{self.api}/state", params={"full": "1"} if full else None)
        return (d or {}).get("data") or {} if isinstance(d, dict) else {}

    async def doctor(self, refresh=False):
        _, d = await self.req("GET", f"{self.api}/doctor", params={"refresh": "1"} if refresh else None)
        return d if isinstance(d, dict) else {}

    async def spend(self):
        _, d = await self.req("GET", f"{self.api}/spend")
        return d if isinstance(d, dict) else {}

    async def action(self, **body):
        """面板的写操作。回的新总览默认打码 —— 这里要按原号找人，默认带 full（body.full=True；要看打码的那份就传 full=False）"""
        body.setdefault("full", True)
        code, d = await self.req("POST", f"{self.api}/action", body=body, tries=1)
        return code, d if isinstance(d, dict) else {}

    async def until(self, fn, timeout=12.0, full=True):
        end = time.monotonic() + timeout * SLOW
        st = {}
        while time.monotonic() < end:
            st = await self.state(full)
            try:
                if fn(st):
                    return st
            except Exception:
                pass
            await asyncio.sleep(0.5)
        return st

    async def set_clock(self, target):
        """把插件的「现在几点」拨到 target（时间戳；测试模式才认）→ 拨好了没有"""
        code, d = await self.action(op="test_clock", offset=float(target) - time.time())
        return code == 200 and (d.get("data") or {}).get("offset") is not None

    async def wait_log(self, needle, count=1, timeout=30.0):
        end = time.monotonic() + timeout * SLOW
        while time.monotonic() < end:
            if self.log_text().count(needle) >= count:
                return True
            await asyncio.sleep(0.5)
        return False

    # ── AstrBot 自己的接口 ──
    async def plugin_config(self):
        _, d = await self.req("GET", "/api/config/get", params={"plugin_name": self.pname})
        return ((d or {}).get("data") or {}).get("config") or {} if isinstance(d, dict) else {}

    async def set_plugin_config(self, changes):
        """改插件配置（WebUI 保存那条路：存盘 + 热重载插件）。changes：{分组: {键: 值}}，合进现在的配置 → (状态码, 回的 JSON)"""
        cur = await self.plugin_config()
        for g, kv in changes.items():
            cur.setdefault(g, {}).update(kv)
        return await self.req("POST", "/api/config/plugin/update", params={"plugin_name": self.pname}, body=cur, tries=1)

    async def session_rule(self, umo, key, value):
        """会话管理（两版都有 /api/session/update-rule：4.29.4 存 sp 里的 session_*_config，4.30 只认 config_overrides）"""
        return await self.req("POST", "/api/session/update-rule", body={"umo": umo, "rule_key": key, "rule_value": value}, tries=1)

    async def create_persona(self, pid, prompt):
        return await self.req("POST", "/api/persona/create", body={"persona_id": pid, "system_prompt": prompt, "begin_dialogs": []}, tries=1)

    async def cron_create(self, umo, note, run_at):
        return await self.req("POST", "/api/cron/jobs", body={"name": "e2e_cron", "session": umo, "note": note, "run_once": True,
                                                              "run_at": run_at}, tries=1)

    async def cron_run(self, job_id):
        return await self.req("POST", f"/api/cron/jobs/{job_id}/run", tries=1)

    async def cron_list(self):
        _, d = await self.req("GET", "/api/cron/jobs")
        data = (d or {}).get("data") if isinstance(d, dict) else None
        return data if isinstance(data, list) else []
