# -*- coding: utf-8 -*-
"""解析器自检：把 reader/samples/ 里的样本逐个解析，打印章数 / 字数 / 首段。

    python reader/tools/make_test_files.py   # 先生成样本
    python reader/tools/test_formats.py      # 再跑这个
"""
import glob
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
READER = os.path.dirname(HERE)
sys.path.insert(0, READER)
import formats

samples = os.path.join(READER, "samples")
paths = sorted(p for p in glob.glob(os.path.join(samples, "*")) if os.path.isfile(p))
if not paths:
    print("reader/samples/ 是空的，先跑 make_test_files.py")
    sys.exit(1)

bad = 0
for p in paths:
    name = os.path.basename(p)
    try:
        b = formats.parse(p)
        secs = b["sections"]
        print("OK  %-14s kind=%-5s title=%-12s secs=%-3d chars=%-6d"
              % (name, b["kind"], b["title"][:12], len(secs), b["chars"]))
        for s in secs[:3]:
            first = s["blocks"][0]["x"][:26] if s["blocks"] else ""
            print("      [%s] %-16s vol=%-10r blocks=%d  %s"
                  % (s["num"], s["title"][:16], s["vol"], len(s["blocks"]), first))
    except Exception as e:
        bad += 1
        print("ERR %-14s %s: %s" % (name, type(e).__name__, e))
        traceback.print_exc()

print("\n%d 个文件，%d 个失败" % (len(paths), bad))
sys.exit(1 if bad else 0)
