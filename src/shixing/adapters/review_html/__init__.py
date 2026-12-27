"""Render an offline review in a trusted, already allocated report directory."""
import json
from pathlib import Path
import unicodedata
from urllib.parse import quote


def resource(root, value):
    if not value:
        return {"reason": "未提供资源"}
    if not isinstance(value, str) or any(c in value for c in ":\\\0"):
        return {"reason": "仅允许本地相对路径"}
    parts = value.split("/")
    if any(p in ("", ".", "..") or p.rstrip(" .") != p or any(ord(c) < 32 for c in p)
           for p in parts):
        return {"reason": "路径无效或越界"}
    item = root
    try:
        for part in parts:
            # APFS may resolve the wrong case. Check stored spelling, allow NFC/NFD.
            target = unicodedata.normalize("NFC", part)
            matches = [p for p in item.iterdir() if unicodedata.normalize("NFC", p.name) == target]
            if len(matches) != 1:
                return {"reason": "文件缺失、大小写不符或名称不唯一"}
            item = matches[0]
            if item.is_symlink() or not item.resolve(strict=True).is_relative_to(root):
                return {"reason": "资源链接或路径越界"}
        if not item.is_file() or item.suffix.casefold() not in (".png", ".jpg", ".jpeg", ".webp"):
            return {"reason": "请提供可显示的 PNG、JPEG 或 WebP"}
    except (OSError, RuntimeError):
        return {"reason": "本地资源不可读"}
    return {"src": quote(item.relative_to(root).as_posix(), safe="/")}


def write_review(directory, report):
    """Write once. The application supplies measured facts and full-resolution references."""
    root = Path(directory).resolve(strict=True)
    data = {k: report.get(k) for k in ("title", "qc", "recipe", "frames", "unavailable", "synthetic", "view", "spots")}
    data["geometry"] = {k: report.get("geometry", {}).get(k) is True for k in ("original", "previous")}
    data["assets"] = {k: resource(root, report.get(k)) for k in ("current", "original", "previous", "coverage", "mask", "seam")}
    template = Path(__file__).with_name("template.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    path = root / "review.html"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(template.replace("/*REPORT*/", payload))
    return path
