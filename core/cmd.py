# -*- coding: utf-8 -*-
"""指令 /说到做到 的回话（不依赖 AstrBot，单测直接用）。

隐私：群里发的指令只列这个群的事，不带 QQ 号；跨对话的列表（别的群、别人私聊里答应的）只在私聊里给 AstrBot 管理员看。
在群里取消一件别处答应的事，回话里不带它的内容（不然私聊里的提醒会被贴进群）。
打码器 mask（main.py 注入）给了：群里「全部」的名字只留第一个字；私聊里「全部」的在哪 / 给谁写成群# / 人# 编号；
要看原号去面板开「显示完整号码」（统一做法一.2：指令回复一律打码）。
谁能管：AstrBot 管理员管全局；这个群的群主 / 群管理员（QQ 给的身份）只管本群 —— 看本群全部、叫醒、取消本群任意一件。
（promise-12）面板里暂停着的重复的事：列表里照列（标「暂停了」），也能用指令取消。
（promise-C7）「/说到做到 试 <编号>」（预览到点那句）在 main.py 里跑（要叫模型、是异步的）；回话的字在这里拼（preview_text）。
（第 8 批 promise-13）rejects：他自己在这个对话里最近没记上的（main.py 按事件上打码的人键 / 对话键挑好、原因写成人话）→
  「/说到做到」看自己的多一行「最近没记上的：……（原因）」；不给 / 给空的 = 老输出一字不变。
  「/说到做到 体检」和第一行的体检汇总在 main.py 里拼（core/checkup.py），这里只在用法里多列一个「体检」。
"""

from . import privacy as pv
from .clock import fmt, span, when_text
from .hold import DOZE, KINDS
from .table import LIVE, is_group, ref_num, seen_in
from .when import repeat_full

CMD = "说到做到"
WAY_TEXT = {"private": "私聊发给他", "group": "在群里 @ 他"}
NO_PERSONA = "[%None]"


def where_label(conv):
    p = str(conv or "").split(":")
    if len(p) >= 3 and p[1] == "GroupMessage":
        return f"群 {p[2]}"
    if len(p) >= 3 and p[1] == "FriendMessage":
        return f"私聊 {p[2]}"
    return str(conv or "")


def item_line(t, now, tz, mask=None):
    """一件事一行；给了 mask（「全部」里列别人的）→ 做什么里出现的他的名字也只留第一个字、长数字换掉"""
    what = t["what"] if mask is None else pv.hide(t["what"], 0, mask, pv.names_of(t.get("who_name")))
    if t.get("kind") == "promise":
        return f"#{t['n']} 没说时间：{what}"
    rf = repeat_full(t, tz)  # （promise-04）「每天，还剩 7 次」「每 2 小时」
    if t.get("status") == "paused" and t.get("pause_until"):  # （v0.3.0）暂停到某个点：到点自己恢复
        paused = f"（暂停到 {when_text(float(t['pause_until']), now, tz)}，到点自己恢复）"
    elif t.get("status") == "paused":
        paused = "（暂停了" + (f"：{t['pause_why']}" if t.get("pause_why") else "") + "）"
    else:
        paused = ""
    return (
        f"#{t['n']} {when_text(t['due'], now, tz)} {what}"
        + (f"（{rf}）" if rf else "")
        + f" → {'私聊' if t.get('via') == 'private' or t.get('scene') != 'group' else '群里 @'}"
        + paused
    )


def _order(t):
    return (t.get("kind") != "task", float(t.get("due") or 0), t.get("n", 0))


def _live(table):
    """还挂着的：还没做的 + 面板里暂停着的（重复的事）"""
    return table.pending(kind=None) + [t for t in table.tasks if t.get("status") == "paused"]


def _name(t, mask):
    """群里「全部」：只写名字（不带号）；打码 → 名字只留第一个字"""
    nm = t.get("who_name") or ""
    return nm if mask is None or not nm else pv.who(nm, t.get("who"), mask)


def _owner(t, mask):
    """私聊里管理员看「全部」：名字 + 号；打码 → 「阿* 人#xxxx」"""
    if mask is None:
        return f"{t.get('who_name') or t.get('who')} {t.get('who')}"
    nm = str(t.get("who_name") or "").strip()
    u = mask.uid(t.get("who"))
    return f"{pv.who(nm, t.get('who'), mask)} {u}" if nm and not nm.isdigit() else u


def _where(conv, mask):
    """私聊里管理员看「全部」的「在哪」：不打码「群 7001 / 私聊 10001」（老样子）；打码「群#xxxx / 私聊 人#xxxx」"""
    if mask is None:
        return where_label(conv)
    p = str(conv or "").split(":")
    if len(p) >= 3 and p[1] == "FriendMessage":
        return f"私聊 {mask.uid(p[2])}"
    return mask.where(conv)


def _say(h, n, mask):
    """约束那一行它说的话：打码时「不理」的那个人的名字也只留第一个字"""
    return pv.hide(h.get("say"), n, mask, pv.names_of(h.get("who_name")))


def _awake(holds, conv, now):
    """（promise-C2）这个对话正「临时醒着」的那条（默认档被叫醒以后的那几分钟）/ None（老的 Holds 没有这个方法 → None）"""
    fn = getattr(holds, "awake", None)
    try:
        return fn(conv, now) if callable(fn) else None
    except Exception:
        return None


def _awake_text(a, now, mask):
    """临时醒着那一行：「临时醒着：睡觉「我去睡了」，再 8 分钟没人找就接着睡（到 08:05）」"""
    left = span(float(a.get("awake_until") or now) - now)
    return f"临时醒着：{KINDS[a['kind']][0]}「{_say(a, 20, mask)}」，再 {left}没人找就接着{DOZE.get(a['kind'], '走开')}"


def _reject_text(r, now, tz):
    """「最近没记上的」里的一条：「今天 14:30「好 明早8点叫你起床」（时间没看懂）」（机器人那句是 main.py 打过码的前 20 个字）"""
    t, say, why = r.get("t"), str(r.get("say") or "").strip(), str(r.get("why") or "核对没通过")
    when = when_text(float(t), now, tz) if t else ""
    return f"{when}「{say}」（{why}）" if say else f"{when}（{why}）".strip()


def run(op, arg, *, table, holds, conv, uid, name, admin, now, tz, label, mask=None, group_admin=False, rejects=None):
    """→ (回话, 要记进「最近发生的」的那一句 / None)
    admin：AstrBot 管理员（管全局；跨对话的列表只在私聊里给它看）。
    group_admin：这个群的群主 / 群管理员（main.py 只认 QQ 给的身份）。真值就算；给的是「群主」「群管理员」这种字就照写进事件。
      只管本群：看本群全部、叫醒（只结束本群的）、取消本群任意一件；私聊里没有群身份，这个参数不算数。
    mask：打码器（main.py 注入 fishkit 的 Masker）；不给 = 老样子原样写（老单测）。
    rejects：（第 8 批 promise-13）看自己的那一页多一行「最近没记上的」：[{t, say, why}]（main.py 只挑他自己在这个对话里的）；
      不给 / 空 = 老样子"""
    op, arg, uid = str(op or "").strip(), str(arg or "").strip(), str(uid)
    group = is_group(conv)
    local = bool(group_admin) and group  # 本群的群主 / 群管
    boss = bool(admin) or local  # 在这儿能管事的
    role = "管理员" if admin else (group_admin if isinstance(group_admin, str) and group_admin else "群管")
    me = pv.who(name, uid, mask)
    if op in ("取消", "cancel", "删", "删除"):
        n = ref_num(arg)
        t = table.find(n) if n is not None else None
        if t is None or t.get("status") not in LIVE:
            return f"没找到还没做的 #{arg or '?'}（用法：/{CMD} 取消 <编号>，编号看 /{CMD}）", None
        own = table.can_edit(t, uid, False)
        if not (own or admin or (local and t.get("conv") == conv)):
            return f"#{t['n']} 不是你的：只有本人或管理员能取消。", None
        table.cancel(t, f"{name or uid}（指令）", now)
        if mask is None:
            ev = f"#{t['n']} 用指令取消了"
        else:
            ev = f"#{t['n']}「{me}」用指令取消了" if own else f"#{t['n']} {role}「{me}」用指令取消了（是别人的）"
        if seen_in(t.get("conv"), conv):
            return f"好，#{t['n']} 取消了：{t['what']}", ev
        return f"好，#{t['n']} 取消了（是在别处答应的，内容不在这儿说）。", ev
    if op in ("全部", "all"):
        if not boss:
            return "只有管理员能看全部。", None
        if group:
            pend = sorted((t for t in _live(table) if t.get("conv") == conv), key=_order)
            lines = [f"{item_line(t, now, tz, mask)}（{_name(t, mask) or '某人'}）" for t in pend[:30]]
            lines += [f"说了就做到：{KINDS[h['kind']][0]}「{_say(h, 20, mask)}」还有 {span(float(h['until']) - now)}" for h in holds.live(conv, now)]
            aw = _awake(holds, conv, now)
            if aw:
                lines.append(_awake_text(aw, now, mask))
            head = "这个群还没做的：\n" if lines else "这个群现在没有还没做的事，它也没说过去睡 / 少说这类话。\n"
            body = head + "\n".join(lines)
            if admin:  # 跨群的只给 AstrBot 管理员（群主 / 群管只管本群）
                body += ("\n" if lines else "") + f"别的群和私聊里的：请私聊我发 /{CMD} 全部"
            return body.rstrip("\n"), None
        pend = sorted(_live(table), key=_order)
        lines = [f"{item_line(t, now, tz, mask)}（{_owner(t, mask)}，{_where(t.get('conv'), mask)}）" for t in pend[:40]]
        snap = holds.snapshot(now)
        lines += [f"说了就做到：{_where(h['conv'], mask)} {h['name']}「{_say(h, 20, mask)}」还有 {h['left_min']} 分钟" for h in snap["live"][:20]]
        lines += [f"{_where(a['conv'], mask)} {_awake_text(a, now, mask)}" for a in (snap.get("awake") or [])[:20]]
        return ("全部还没做的：\n" + "\n".join(lines)) if lines else "现在没有还没做的事，它也没说过去睡 / 少说这类话。", None
    if op in ("叫醒", "wake"):
        if not boss:
            return "只有管理员能叫醒。", None
        aw = _awake(holds, conv, now)  # （promise-C2）临时醒着的那条也彻底结束：不再接着睡
        n = holds.release(conv=conv, by=name or uid, now=now)
        if not n:
            return "这里没有要叫醒的：它没说过去睡 / 少说这类话。", None
        ev = f"{where_label(conv)} {role}用指令叫醒了" if mask is None else f"{mask.where(conv)} {role}「{me}」用指令叫醒了"
        return f"好，叫醒了：这里它说过的 {n} 条（去睡 / 少说这类）结束了。" + ("（它刚才是临时醒着：不会再接着睡了）" if aw else ""), ev
    if op:
        return (f"用法：/{CMD}（看机器人答应你的事）· /{CMD} 取消 <编号>" + (f" · /{CMD} 全部 · /{CMD} 叫醒 · /{CMD} 体检" if boss else "")
                + (f" · 私聊里 /{CMD} 试 <编号>（预览提醒时说的那句话）" if admin else "")), None
    here = sorted(
        (t for t in _live(table) if str(t.get("who")) == uid and seen_in(t.get("conv"), conv)), key=_order
    )
    past = [
        t
        for t in table.tasks
        if str(t.get("who")) == uid and t.get("status") in ("done", "missed") and seen_in(t.get("conv"), conv)
    ][-3:]
    lines = [item_line(t, now, tz) for t in here[:12]]  # 群里只列这个群的；私聊里还有他在各个群里的（群里本来就看得到）
    if past:
        lines.append("最近：" + "；".join(f"#{t['n']} {t['what'][:16]}（{'做了' if t['status'] == 'done' else '没做成'}）" for t in past))
    # （promise-13）他自己在这儿最近没记上的：机器人说了「提醒你」、表里却没有 —— 原因不用去翻日志
    rj = [_reject_text(r, now, tz) for r in list(rejects or [])[-3:] if isinstance(r, dict)]
    if rj:
        lines.append("最近没记上的：" + "；".join(rj))
    live = holds.live(conv, now)
    if live:
        lines.append(
            "这里正在生效的：" + "；".join(f"{KINDS[h['kind']][0]}「{h['say'][:16]}」还有 {span(float(h['until']) - now)}" for h in live)
        )
    aw = _awake(holds, conv, now)
    if aw:
        lines.append("这里：" + _awake_text(aw, now, mask))
    head = f"机器人答应你的事（{label}，现在 {fmt(now, tz, '%H:%M')}）：\n" if here else "机器人在这儿没有答应你、还没做的事。\n"
    tail = f"\n取消：/{CMD} 取消 <编号>" + (f"；管理员：/{CMD} 全部 · /{CMD} 叫醒" if boss else "")
    return head + "\n".join(lines) + tail, None


def persona_label(pid):
    """预览里的「人格」：[%None] = 这个对话设了不要人格；没有 → 没有人格；别的照写人格的名字（机器人主人起的名，不是群友的）"""
    if pid == NO_PERSONA:
        return "不用人格（这个对话设了不要）"
    return str(pid) if pid else "没有人格"


def preview_text(res, t, now, tz, mask=None, left=None):
    """「/说到做到 试 <编号>」的回话（私聊里给 AstrBot 管理员；main.py 跑完 runner.preview 再拼）：
    这件事（在哪 / 给谁写成编号）、到点会怎么发、写出来的那句（他的名字只留第一个字）、用的模型 / 人格 / 带了几句聊天；
    没写的说原因（预检查没过的没叫模型，不算名额）。mask=None = 不打码（老单测的写法）"""
    who = pv.who(t.get("who_name"), t.get("who"), mask) or "某人"
    out = [f"预览（不发、不改、不记）：{item_line(t, now, tz, mask)}（{_where(t.get('conv'), mask)}「{who}」）"]
    if res.get("ok"):
        said = pv.hide(res.get("text"), 0, mask, pv.names_of(t.get("who_name")))
        out.append(f"到点会{WAY_TEXT.get(res.get('way'), '发出去')}：{said}" + ("（系统提示）" if res.get("by") == "系统提示" else ""))
    else:
        out.append(f"没写成：{res.get('why') or '模型没写出要说的话'}")
    if res.get("model") or res.get("persona_how"):
        bits = [f"模型 {res.get('model') or '对话在用的那个'}", f"人格 {persona_label(res.get('persona'))}"]
        bits.append(f"带了最近 {res['history']} 句聊天" if res.get("history") else "没带聊天记录")
        out.append(" · ".join(bits))
    out += [f"另外：{x}" for x in res.get("notes") or []]
    if left is not None:
        out.append(f"今天还能预览 {left} 次。")
    return "\n".join(out)
