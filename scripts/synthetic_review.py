"""Offline alignment chart, generated with the standard library. No photographs."""
import math
from pathlib import Path
import random
import struct
import sys
import zlib

from shixing.adapters.review_html import write_review


def chart(path, tint, width=2048, height=1024):
    rng = random.Random(42)
    rows = []
    for y in range(height):
        b = int(26 + 40*y/height)
        row = bytearray([0]) + bytearray((b//2, b, b+tint))*width
        if y % 128 == 0:
            row = bytearray([0])+bytearray((55,85,110))*width
        for x in range(0, width, 128):
            row[1+3*x:4+3*x] = bytes((55,85,110))
        rows.append(row)
    for _ in range(3600):
        x, y = rng.randrange(4,width-4), rng.randrange(4,height-4)
        r = rng.choice([0,0,0,1,1,2,3])
        for dx in range(-r,r+1):
            for dy in range(-r,r+1):
                v = int(229*math.exp(-(dx*dx+dy*dy)/(r+0.3)))
                i = 1+(x+dx)*3
                if v > 48:
                    rows[y+dy][i:i+3] = bytes((v,v,min(255,v+tint)))
    def chunk(tag, data):
        return struct.pack(">I",len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag+data))
    header = struct.pack(">IIBBBBB",width,height,8,2,0,0,0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",header)+
                     chunk(b"IDAT",zlib.compress(b"".join(rows)))+chunk(b"IEND",b""))


def generate(root):
    root.mkdir(parents=True, exist_ok=False)
    assets = root / "合成 图"
    assets.mkdir()
    chart(assets / "原片 #1.PNG", 15)
    chart(assets / "当前.png", 55)
    chart(assets / "上版.png", 32)
    chart(assets / "小图.png", 42, 512, 256)
    report = dict(title="星点与网格 · 对照练习", synthetic=True, current="合成 图/当前.png",
                  original="合成 图/原片 #1.PNG", previous="合成 图/上版.png",
                  geometry=dict(original=True, previous=True),
                  recipe="合成色阶与网格，只演示交互。没有应用真实配方。",
                  frames=["左侧原片、上版和右侧当前版均为程序生成的定位图。"],
                  qc=dict(status="unknown", checks=[dict(name="geometry", status="unknown",
                          value=None, unit="px", sample_count=0, reason="未运行质检，网格只用于交互测试。",
                          suggested_fix="请勿用作实拍结论。")]),
                  unavailable=["无实拍数据，不提供计算覆盖率。"])
    print(write_review(root, report))
    report.update(original="合成 图/小图.png", geometry=dict(original=True, previous=False),
                  title="几何降级练习", coverage="合成 图/小图.png",
                  unavailable=["覆盖图位置使用合成网格占位，无测量含义。"])
    # Independent sibling reports with their own contained resources.
    import shutil
    for label in ("几何", "缺图"):
        folder = root / label
        shutil.copytree(assets, folder / assets.name)
        if label == "缺图":
            report.update(title="缺图练习", current="缺失.png", coverage=None)
        print(write_review(folder, report))


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
