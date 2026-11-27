#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""README 里那两张表（「常见问题」「和别的插件一起装」）用代码里的同一份数据重新生成（不用装 AstrBot）：
    python tests/readme_tables.py           # 只打印两张表
    python tests/readme_tables.py --write   # 把 README.md 里的这两张表换成新的（别的字一个不动）
数据：core/checkup.faq_md()（FAQ：跟面板「哪里不对」、体检的「改：」同一份）、core/yields.md()（YIELDS：跟体检「让路」、面板让路表同一份）。
改了 FAQ / YIELDS / 配置的中文名以后跑一次 --write；tests/test_files.py 逐字对 README 里的表。"""

import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parent.parent
# 两张表的表头（README 里从这一行起、连着以「|」开头的几行就是这张表）
HEADS = ("| 症状 | 先看什么 | 改哪项 |", "| 插件 / AstrBot 功能 | 一起装会怎样 | 为什么 | 去哪关 / 要不要改 |")


def tables(d=D):
    """→ (常见问题那张表, 和别的插件一起装那张表)"""
    d = Path(d)
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))
    from core import checkup as ck
    from core import yields as yd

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
    p = D / "README.md"
    old = p.read_bytes().decode("utf-8")
    text = render(old, new)
    found = [h for h in HEADS if h in old]
    if len(found) != len(HEADS):
        print(f"README.md 里没找到表头：{[h for h in HEADS if h not in found]}（先手动放一张，再跑 --write）")
        return 1
    if text == old:
        print("README.md 里的两张表已经是最新的")
        return 0
    p.write_bytes(text.encode("utf-8"))
    print("README.md 里的两张表换成新的了")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
