"""Read-only ARW inspection and conservative composition selection."""
from collections import Counter
from datetime import datetime
import io
import hashlib
import cv2
import exifread
import numpy as np
import rawpy
from shixing.contracts.local import ENGINE, VERSION, check, uid

TIME = "%Y:%m:%d %H:%M:%S"


def orient(a, code):
    if code not in range(1, 9):
        raise ValueError("orientation")
    # EXIF 5 and 7 reflect about opposite diagonals.
    return (a, a[:, ::-1], a[::-1, ::-1], a[::-1], a.swapaxes(0, 1),
            np.rot90(a, -1), a.swapaxes(0, 1)[::-1, ::-1], np.rot90(a))[code - 1]


def signed(dn, black, white):
    if white <= black:
        raise ValueError("invalid sensor range")
    return (dn.astype(np.float32) - black) / (white - black)


def green(raw):
    pattern = raw.raw_colors_visible[:2, :2]
    colors = [chr(raw.color_desc[k]) for k in pattern.flat]
    if sorted(colors) != list("BGGR") or raw.raw_pattern.shape != (2, 2):
        raise ValueError("non-Bayer")
    planes = []
    for i, j in np.ndindex(2, 2):
        c = int(pattern[i, j])
        if raw.color_desc[c] == ord("G"):
            planes.append(signed(raw.raw_image_visible[i::2, j::2],
                                 raw.black_level_per_channel[c], raw.white_level))
    return (planes[0] + planes[1]) * .5


def inspect(data):
    tags = exifread.process_file(io.BytesIO(data), details=False)
    def val(name):
        return float(tags["EXIF " + name].values[0])
    stamp = str(tags["EXIF DateTimeOriginal"])
    datetime.strptime(stamp, TIME)
    ori = int(tags["Image Orientation"].values[0])
    meta = dict(model=str(tags["Image Model"]).strip(), timestamp=stamp, orientation=str(ori),
                exposure=val("ExposureTime"), aperture=val("FNumber"), iso=val("ISOSpeedRatings"),
                focal=val("FocalLength"))
    if any(not 0 < meta[k] < 1e7 for k in ("aperture", "exposure", "iso", "focal")):
        raise ValueError("invalid exif")
    with rawpy.imread(io.BytesIO(data)) as raw:
        image = orient(green(raw), ori)
        h, w = image.shape
        meta.update(height=2*h, width=2*w)
        small = cv2.resize(image, (1024, 768), interpolation=cv2.INTER_AREA)
    return meta, small


def features(small):
    residual = small - cv2.GaussianBlur(small, (0, 0), 2)
    scale = max(float(np.median(np.abs(residual))) * 1.4826, 1e-10)
    stars = np.clip(residual / scale - 2, 0, 40).astype("f")
    tiles = cv2.resize(small, (24, 16), interpolation=cv2.INTER_AREA)
    return stars, tiles / max(float(np.median(tiles)), scale)


def transition(a, b, x, y):
    diff = datetime.strptime(b["timestamp"], TIME) - datetime.strptime(a["timestamp"], TIME)
    dt = diff.total_seconds()
    (dx, dy), response = cv2.phaseCorrelate(x, y)
    boundary = None
    if any(a[k] != b[k] for k in ("width", "height", "orientation", "model", "iso", "exposure", "focal")):
        boundary = "拍摄参数或方向变化"
    elif dt > max(45, a["exposure"] * 4):
        boundary = "时间不连续"
    elif response < .10 or np.hypot(dx, dy) > max(5, .25 * dt):
        boundary = "星场相关性不足或位移异常"
    return dict(dx=round(dx, 4), dy=round(dy, 4), response=round(response, 5),
                gap_seconds=dt, boundary=boundary)


def assess(rows, tiles):
    if len(rows) < 3:
        for row in rows:
            row["flags"].append("样本不足")
        return
    values = np.stack([tiles[r["frame_id"]] for r in rows])
    delta = values - np.median(values, axis=0)
    scatter = 1.4826 * np.median(np.abs(delta), axis=0)
    for row, d in zip(rows, delta):
        # Require spatial support for dark patches. A very bright tile alone warrants review.
        dark = d < -np.maximum(.28, 5*scatter)
        bright = d > np.maximum(.7, 6*scatter)
        if bright.any() or dark.sum() >= 3:
            mask = bright if bright.any() else dark
            r, c = np.unravel_index(np.argmax(np.abs(d)*mask), mask.shape)
            row["flags"].append("局部强光" if bright.any() else "局部变暗")
            row["evidence"] = dict(row=int(r)+1, column=int(c)+1,
                                   relative_change=round(float(d[r, c]), 3), affected_tiles=int(mask.sum()))


def analyze(inputs, progress=lambda *args: None, decoder=inspect, preview=None):
    frames, paths, groups, tiles = {}, {}, [], {}
    for index, (alias, path) in enumerate(inputs):
        progress("fingerprint", index, len(inputs))
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        fid = "f_" + digest
        paths.setdefault(fid, []).append(alias)
        if fid in frames:
            continue
        # Defer decoding until sorted by timestamp would require a second file read.
        row = frames[fid] = dict(frame_id=fid, digest=digest, meta=None, time_status="unknown",
                                 neighbor_ids=[], flags=[], evidence=None, pair=None, decision="待复核")
        try:
            meta, small = decoder(data)
            if meta["model"] != "ILCE-6400":
                row["flags"].append("尚未验证的相机")
            row.update(meta=meta, time_status="exif")
            # Store compact, bounded star responses for sorted pair evaluation.
            stars, tiles[fid] = features(small)
            row["_stars"] = (stars * 6).astype("uint8")
        except (KeyError, IndexError, TypeError, ZeroDivisionError):
            row["flags"].append("缺少必要元数据或文件损坏")
        except (rawpy.LibRawError, ValueError, OSError, EOFError, OverflowError, cv2.error):
            row["flags"].append("无法解码或标定无效")
        else:
            if preview:
                preview(fid, small, meta)
    rows = sorted(frames.values(), key=lambda r: ((r["meta"] or {}).get("timestamp", "~"), r["frame_id"]))
    times = Counter(r["meta"]["timestamp"] for r in rows if r["meta"])
    prev = last = None
    for row in rows:
        if not row["meta"]:
            groups.append([row])
            continue
        img = row.pop("_stars").astype("f")
        if times[row["meta"]["timestamp"]] > 1:
            row["time_status"] = "tie"
            row["flags"].append("时间戳重复")
        if prev:
            row["pair"] = transition(prev["meta"], row["meta"], last, img)
            # Time neighbors are evidence, independent of stack eligibility.
            if 0 < row["pair"]["gap_seconds"] <= max(45, row["meta"]["exposure"] * 4):
                prev["neighbor_ids"].append(row["frame_id"])
                row["neighbor_ids"].append(prev["frame_id"])
        if not prev or row["pair"]["boundary"]:
            groups.append([])
        groups[-1].append(row)
        prev, last = row, img
    base = dict(schema_version=VERSION, engine=ENGINE, manifest_id=uid("m", [ENGINE, sorted(frames)]))
    plans, summaries = [], []
    for group in groups:
        if group[0]["meta"]:
            assess(group, tiles)
        ids = [r["frame_id"] for r in group]
        gid = uid("g", ids)
        flags = sorted({f for r in group for f in r["flags"]})
        reasons = []
        if group[0]["pair"]:
            reasons.append(group[0]["pair"]["boundary"])
        mixed = len({r["meta"]["aperture"] for r in group if r["meta"]}) > 1
        if mixed:
            flags.append("光圈变化")
            reasons.append("同构图存在光圈变化，暂不自动混堆")
        for flag in flags:
            flagged = [r for r in group if flag in r["flags"]]
            if flagged:
                reasons.append(f"{len(flagged)} 帧{flag}，需复核")
        clean = [r["frame_id"] for r in group if not r["flags"]]
        plan_id = ref = None
        if len(clean) >= 3 and not mixed:
            ref = clean[len(clean)//2]
            # Bound the travel on either side of the reference. Accumulate measured
            # phase shifts in sensor pixels, including intervening rejected frames.
            if len(clean)>3:
                meta=group[0]["meta"]
                step=np.array([[r["pair"]["dx"]*meta["width"]/1024,
                                r["pair"]["dy"]*meta["height"]/768] for r in group[1:]])
                drift=np.vstack((np.zeros(2),np.cumsum(step,axis=0)))
                distance=np.linalg.norm(drift-drift[ids.index(ref)],axis=1)
                radius=.0075*max(meta["width"],meta["height"])
                window=[k for k,d in zip(ids,distance) if d<=radius and k in clean]
                if 3<=len(window)<len(clean):
                    reasons.append(f"相对参考帧估计位移超过 {radius:.1f} px 的 {len(clean)-len(window)} 帧留作备选")
                    clean=window
            plan_id = uid("p", [base, gid, clean, ref])
            plans.append(check("plan", dict(**base, group_id=gid, plan_id=plan_id,
                                             ordered_ids=clean, reference_id=ref)))
            reasons.append(f"同参数、星场连续，推荐 {len(clean)} 帧")
            for row in group:
                if not row["flags"]:
                    row["decision"] = "参考帧" if row["frame_id"] == ref else ("推荐" if row["frame_id"] in clean else "远端备选")
        elif len(clean) < 3:
            reasons.append("可靠帧不足 3 张")
        summaries.append(dict(group_id=gid, members=ids, plan_id=plan_id, reference_id=ref,
                              frame_count=len(ids), recommended_count=len(clean) if ref else 0,
                              flags=flags, reasons=reasons))
    progress("manifest", len(inputs), len(inputs))
    return check("manifest", dict(**base, frames=rows, groups=summaries,
                                  duplicates=len(inputs)-len(rows))), plans, paths
