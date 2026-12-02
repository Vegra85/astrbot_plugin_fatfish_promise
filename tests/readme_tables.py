#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""README / docs 里那两张表（README「常见问题」、docs/详细说明.md「和别的插件一起装」）用代码里的同一份数据重新生成（不用装 AstrBot）：
    python tests/readme_tables.py           # 只打印两张表
    python tests/readme_tables.py --write   # 把 README.md、docs/详细说明.md 里的这两张表换成新的（别的字一个不动）
数据：core/checkup.faq_md()（FAQ：跟体检里每一项下面带的那条常见问题同一份）、core/yields.md()（YIELDS：跟体检「同类插件」同一份）。
改了 FAQ / YIELDS / 配置的中文名以后跑一次 --write；tests/test_files.py 逐字对这两张表。"""

import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent.parent
# 两张表的表头（从这一行起、连着以「|」开头的几行就是这张表）
HEADS = ("| 症状 | 先看什么 | 改哪项 |", "| 插件 / AstrBot 功能 | 一起装会怎样 | 为什么 | 去哪关 / 要不要改 |")
FILES = ("README.md", "docs/详细说明.md")  # （v0.3.0）README 只留常见问题那张；同类插件表挪到了 docs/详细说明.md


def load_fishkit(d=D):
    """插件自带的 fishkit.py（v0.3.0 起「去哪改」用它的位置表）。载入时不让它 import astrbot（fishkit 开头会懒加载 astrbot.api 的
    logger；装了 AstrBot 的环境里一 import 就会在当前目录建 data/ —— 统一做法五.1）：先把 astrbot 占成 None，载完再拿掉"""
    import importlib.util

    block = [k for k in ("astrbot", "astrbot.api") if k not in sys.modules]
    for k in block:
        sys.modules[k] = None
    try:
        spec = importlib.util.spec_from_file_location("fishkit_readme_tables", Path(d) / "fishkit.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for k in block:
            sys.modules.pop(k, None)
    return mod


def mount_where(ck, d=D):
    """跟 main.py 导入时挂的一样（README 的「常见问题」表不知道用户是哪版 AstrBot：两版不一样的地方两版都写）"""
    fk = load_fishkit(d)
    ck.WHERE = lambda ref, schema=None, astrbot="": fk.where_text(ref, schema=schema, plugin="astrbot_plugin_fatfish_promise",
                                                                 name="鱼力max · 说到做到", astrbot=astrbot)
    return fk


def tables(d=D):
    """→ (常见问题那张表, 和别的插件一起装那张表)"""
    d = Path(d)
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))
    from core import checkup as ck
    from core import yields as yd

    if not callable(ck.WHERE):
        mount_where(ck, d)
    schema = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
    return ck.faq_md(schema), yd.md()


def render(text, new):
    """text 里以 HEADS 开头的表换成 new 里对应的那张（按表头认）；没有表头的地方原样。换行符照原文（\\n 或 \\r\\n）"""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    out, i = [], 0
    while i < len(lines):
        hit = next((k for k, h in enumerate(HEADS) if lines[i] == h), None)
        if hit is None:
            out.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and lines[j].startswith("|"):
            j += 1
        out.extend(new[hit].split("\n"))
        i = j
    return nl.join(out)


def main(argv):
    new = tables()
    if "--write" not in argv:
        print("\n\n".join(new))
        return 0
    found, changed = set(), []
    for name in FILES:
        p = D / name
        if not p.is_file():
            continue
        old = p.read_bytes().decode("utf-8")
        found |= {h for h in HEADS if h in old}
        text = render(old, new)
        if text != old:
            p.write_bytes(text.encode("utf-8"))
            changed.append(name)
    miss = [h for h in HEADS if h not in found]
    if miss:
        print(f"README.md / docs/详细说明.md 里没找到表头：{miss}（先手动放一张，再跑 --write）")
        return 1
    print("换成新的了：" + "、".join(changed) if changed else "两张表已经是最新的")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
