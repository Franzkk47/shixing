"""Additional disk budget for a new pass, excluding the read-only source files."""
from math import ceil
from .project import Problem

GIB = 1024**3
DEFAULT_PIXELS = 6024 * 4024


def estimate(inputs, scan=None):
    count = len(inputs)
    source = sum(path.stat().st_size for _, path in inputs)
    if scan is None:
        pixels = [DEFAULT_PIXELS] if count >= 3 else []
    else:
        frames = {r["frame_id"]: r["meta"] for r in scan["manifest"]["frames"]}
        refs = [frames[p["reference_id"]] for p in scan["plans"]]
        pixels = [m["width"] * m["height"] for m in refs]
    # Per pixel: 32 bytes of stack arrays, 12 display, 6 TIFF, plus an
    # allowance for masks, JPEGs, previews and reports. Thumbnails scale by file.
    added = sum(pixels) * 58 + count * 256 * 1024
    minimum = max(5, ceil(added / GIB) + 1) * GIB
    return dict(count=count, source=source, groups=len(pixels), scanned=scan is not None,
                added=added, minimum=minimum, version=max(pixels,default=DEFAULT_PIXELS)*14)


def project_estimate(project, scan=None, recursive=False):
    try:
        return estimate(project.inputs(recursive),scan)
    except (OSError, Problem):
        # Existing outputs must remain viewable when the source is offline.
        return None


def describe(plan, free):
    required = plan["minimum"] if plan else 5*GIB
    prefix = f"工作盘建议至少空余 {required//GIB} GiB，当前 {free/GIB:.1f} GiB。"
    if free < required:
        prefix += "低于建议值，请先释放空间。"
    if not plan:
        return prefix+"暂时无法统计原片。"
    count, source = plan["count"], plan["source"]
    prefix += f" {count} 张 RAW（{source/1024**2:.1f} MiB）。"
    if not plan["groups"]:
        return prefix+("暂无可堆栈的推荐组。" if plan["scanned"] else "同一构图至少需要 3 张。")
    scope = f'全部 {plan["groups"]} 组' if plan["scanned"] else "暂按 1 组"
    ratio = f'（原片的 {plan["added"]/source:.1f} 倍）' if source else ""
    return (prefix+f'{scope}各堆栈一次并导出首版 JPG 和 16 位 TIFF，'
            f'预计新增 {plan["added"]/GIB:.2f} GiB{ratio}。'
            f'每多调一版约 {plan["version"]/1024**2:.0f} MiB。')
