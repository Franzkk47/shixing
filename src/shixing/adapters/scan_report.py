"""Offline contact sheet. Diagnostic luminance samples are never used as masters."""
from html import escape
import cv2
import numpy as np


def thumbnail(out, key, image, meta):
    width = 480 if meta["width"] > meta["height"] else 320
    vals = cv2.resize(image, (width, round(width*meta["height"]/meta["width"])), interpolation=cv2.INTER_AREA)
    peak = max(float(np.percentile(vals, 97)), 1e-9)
    view = np.uint8(np.clip(np.arcsinh(np.maximum(0, vals)/peak*1.7)*120, 0, 255))
    (out / (key + ".jpg")).write_bytes(cv2.imencode(".jpg", view)[1].tobytes())


def report(out, m, names):
    frames = {f["frame_id"]: f for f in m["frames"]}
    pieces = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'">
<title>拾星 · 选片复核</title><style>
body{background:#0c1017;color:#eef4f9;max-width:1340px;margin:auto;padding:36px 4vw 80px;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}
header,section{border-bottom:1px solid #374352;padding-bottom:28px}section{padding-top:14px}
h1,h2,p{margin:6px 0}small,p,code{color:#a6b7c9}b,a{color:#9de6dc}em{color:#ffcb7d;font-style:normal}
main{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(212px,100%),1fr));margin:16px 0}
article{background:#171f2b;border-radius:8px;overflow:hidden;overflow-wrap:anywhere}
article div{padding:12px}figure{margin:0;position:relative}img{width:100%;display:block}
i{position:absolute;border:2px solid #ffbd51;box-shadow:0 0 0 1px #352300;transform:translate(-50%,-50%);width:7%;aspect-ratio:1;border-radius:50%}
code{font-size:12px;overflow-wrap:anywhere}small{display:block}</style><header><b>拾星　/　只读扫描</b>""",
        f'<h1>{len(frames)} 张独立原片 · {len(m["groups"])} 组 · {sum(g["recommended_count"] for g in m["groups"])} 张推荐</h1>',
        f'<p>重复文件 {m["duplicates"]} 个。仅展示单帧绿色通道的自适应亮度缩略图，不用于比较绝对曝光或判断星点锐度。</p>',
        '<p>金圈标出变化最大的区域。按 16 行 × 24 列比较同组归一化亮度，左上为第 1 行第 1 列。强光来源未判定。</p>',
        '<a href="manifest.json">查看测量记录</a></header>']
    for n, group in enumerate(m["groups"], 1):
        pieces.append(f'<section><h2>{n:02}　{group["frame_count"]} 张　/　推荐 {group["recommended_count"]} 张</h2>')
        pieces.append('<p>' + escape(" · ".join(group["reasons"])) + '</p><main>')
        for key in group["members"]:
            f = frames[key]
            pieces.append('<article><figure>')
            if f["meta"]:
                pieces.append(f'<img loading="lazy" alt="单帧亮度" src="{key}.jpg">')
            ev = f["evidence"]
            if ev:
                pieces.append(f'<i style="left:{(ev["column"]-.5)/24*100}%;top:{(ev["row"]-.5)/16*100}%"></i>')
            pieces.append('</figure><div>' + escape(names[key][0]) + '<br>')
            label = escape(" · ".join(f["flags"]) or f["decision"])
            tag = "em" if f["decision"] == "待复核" else "b"
            pieces.append(f'<{tag}>{label}</{tag}>')
            if ev:
                pieces.append(f'<small>第 {ev["row"]} 行 {ev["column"]} 列 · 变化 {ev["relative_change"]:+.2f} · {ev["affected_tiles"]} 格异常</small>')
            if f["meta"]:
                meta = f["meta"]
                pieces.append(f'<small>{escape(meta["timestamp"][-8:])}　{meta["exposure"]:g}s　ƒ/{meta["aperture"]:g}　ISO {meta["iso"]:g}</small>')
            if f["neighbor_ids"]:
                pieces.append('<small>时间邻帧　' + escape(' / '.join(names[i][0] for i in f["neighbor_ids"])) + '</small>')
            if f["pair"]:
                pieces.append(f'<small>与前帧相关响应 {f["pair"]["response"]:.4f}</small>')
            pieces.append('</div></article>')
        pieces.append('</main><code>' + (group["plan_id"] or "无自动计划") + '</code></section>')
    (out / "review.html").write_text("".join(pieces) + "</html>", "utf8")