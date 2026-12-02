# -*- coding: utf-8 -*-
"""给人看的时候怎么写「谁」「在哪」「原话」（不依赖 AstrBot，单测直接用）。

打码器 mask 从 main.py 注入：fishkit 的 Masker（只用它的 where / uid / name / text 四个方法，duck typing）。
core 不 import fishkit —— 好几个单测把 core 当顶层包导入，相对导入越界会挂。
mask=None = 老样子原样写：core 的老单测、没接打码器的调用方靠这个；插件里一律给。

存档里照旧存原号（到点要 @ 人、要私聊发）；日志、面板、「最近发生的」、指令回复才过这里（鱼力max 统一做法一.2）：
  对话 → 群#xxxx / 私聊（人#xxxx）；号码 → 人#xxxx；名字 → 只留第一个字；原话 → 截短（日志 20 字、面板 60 字）、5 位以上的数字换掉。
面板带 full=1（统一做法四.4「显示完整号码」）时照老名字给原值，另加 raw_id / raw_name。
"""

import re

LABELS = ("面板", "管理员", "对方是别人家的 AI", "插件", "到点", "?")  # 「谁取消的 / 谁叫回来的 / 谁停的 / 谁恢复的」里不是人名的那几种：照写
ORDER = "（指令）"  # 用指令取消的记成「名字（指令）」
LOG_SAY = 20  # 日志里的原话最多几个字
PANEL_SAY = 60  # 面板里的原话最多几个字
_CONV = re.compile(r"[A-Za-z0-9_.-]+:(?:GroupMessage|FriendMessage):[A-Za-z0-9_-]+")
_LABEL = re.compile(r"(群|私聊) (\d+)")  # 老版本指令写的「群 7001」「私聊 10001」
_QUOTE = re.compile(r"「([^「」]*)」")


def names_of(*names):
    """要在原话里换掉的名字：只换 2 个字以上的（一个字的名字换了会误伤别的字）"""
    return [str(n) for n in names if n and len(str(n).strip()) >= 2]


def who(name, uid, mask):
    """一个人：不打码 → 名字（没名字写号，老样子）；打码 → 名字只留第一个字，没名字 / 名字就是号 → 人#编号"""
    s = str(name or "").strip()
    if mask is None:
        return str(name or uid or "")
    if not s or s.isdigit():
        return mask.uid(s or uid)
    return mask.name(s)


def by(s, mask):
    """「谁取消的 / 谁叫回来的」：名字、「名字（指令）」、号，或者「面板」这种固定的字"""
    s = str(s or "")
    if mask is None or not s:
        return s
    tail = ORDER if s.endswith(ORDER) else ""
    core = s[: len(s) - len(tail)]
    if not core or core in LABELS:
        return s
    return (mask.uid(core) if core.isdigit() else mask.name(core)) + tail


def where(conv, mask):
    """对话（平台:GroupMessage:群号 / 平台:FriendMessage:QQ号）：不打码原样；打码 → 群#xxxx / 私聊（人#xxxx）"""
    return str(conv or "") if mask is None else mask.where(conv)


def hide(s, n, mask, names=()):
    """原话 / 做什么：不打码 → 老样子截 n 个字（0 = 不截）；打码 → 先把这个人的名字换成首字，再截到 n 个字、长数字换掉"""
    s = str(s or "")
    if mask is None:
        return s[:n] if n else s
    for nm in names:
        s = s.replace(nm, mask.name(nm))
    return mask.text(s, n)


def log_say(s, old_n, mask, names=()):
    """日志里的原话：不打码按老样子截 old_n 个字；打码截 20 个字"""
    return hide(s, old_n if mask is None else LOG_SAY, mask, names)


# ───────── 面板（main.snapshot 用；full = 「显示完整号码」打开了）─────────
def panel_task(x, mask, full=False):
    """承诺表的一行（Table.view 给的拷贝，原地改；hist 另拷一份，别改到存档里的）"""
    x["hist"] = [dict(h) for h in x.get("hist") or []]
    raw_id, raw_name = str(x.get("who") or ""), str(x.get("who_name") or "")
    if full:
        x["raw_id"], x["raw_name"] = raw_id, raw_name
        return x
    nm = names_of(raw_name)
    x["conv"] = mask.where(x.get("conv"))
    x["who"] = mask.uid(raw_id) if raw_id else ""
    x["who_name"] = mask.name(raw_name) if raw_name.strip() else ""
    x["by"] = mask.uid(x["by"]) if x.get("by") else ""
    for k in ("cancel_by", "paused_by"):
        if x.get(k):
            x[k] = by(x[k], mask)
    for k, n in (("what", 0), ("say", PANEL_SAY), ("ask", PANEL_SAY)):
        if x.get(k):
            x[k] = hide(x[k], n, mask, nm)
    for h in x["hist"]:
        if h.get("text"):
            h["text"] = hide(h["text"], PANEL_SAY, mask, nm)
    return x


def panel_hold(r, mask, full=False):
    """正在生效的约束（Holds.snapshot 给的新字典，原地改）或者结束了的那条（存档里的，先拷一份）"""
    r = dict(r)
    raw_id, raw_name = str(r.get("who") or ""), str(r.get("who_name") or "")
    if full:
        r["raw_id"], r["raw_name"] = raw_id, raw_name
        return r
    r["conv"] = mask.where(r.get("conv"))
    r["who"] = mask.uid(raw_id) if raw_id else ""
    r["who_name"] = mask.name(raw_name) if raw_name.strip() else ""
    if "by" in r:
        r["by"] = by(r.get("by"), mask)
    woke = str(r.get("woke_by") or "")
    if woke:  # （11-27 复查）临时醒着 → 接着睡的那条：中间叫醒它的人（名字；没昵称时存的是号 → 人#）
        r["woke_by"] = by(woke, mask)
    if r.get("say"):
        r["say"] = hide(r["say"], PANEL_SAY, mask, names_of(raw_name, "" if woke.isdigit() else woke))
    return r


def panel_note(x, mask, full=False):
    """「没记上」那几条（给模型看的，里面「」是模型写的做什么，可能带名字）：默认去掉 uid / conv，「」里的只留第一个字"""
    if full:
        return dict(x)
    return {"id": x.get("id"), "text": old_text(x.get("text"), mask), "t": x.get("t")}


def panel_event(e, mask, full=False):
    """「最近发生的」：这一版起写进存档前就打过码（带 masked 标记）；老版本记的没打码 → 默认按 old_text 打码显示"""
    e = dict(e)
    if not full and not e.get("masked"):
        e["text"] = old_text(e.get("text"), mask)
    return e


def old_text(s, mask):
    """升级前记的那几条：对话换成编号；「」里的字只留第一个字（分不清是名字还是原话，一律当名字）；长数字换掉"""
    s = _CONV.sub(lambda m: mask.where(m.group(0)), str(s or ""))
    s = _LABEL.sub(lambda m: mask.where(("_:GroupMessage:" if m.group(1) == "群" else "_:FriendMessage:") + m.group(2)), s)
    s = _QUOTE.sub(lambda m: "「" + (mask.name(m.group(1)) if m.group(1).strip() else "") + "」", s)
    return mask.text(s, 0)
