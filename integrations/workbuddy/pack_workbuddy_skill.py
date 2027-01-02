#!/usr/bin/env python3
"""Validate and package the WorkBuddy Skill into an upload-ready ZIP archive.

Ensures:
- First-level ZIP root directly contains SKILL.md (no extra outer wrapper folder).
- Required WorkBuddy Open Platform frontmatter fields are present and non-empty.
- Referenced @references/, scripts/, and templates/ files exist.
- No OS junk files (__MACOSX, .DS_Store, Thumbs.db, __pycache__, *.pyc).
- Final ZIP size stays well under the 3 MB open platform limit.
"""

from __future__ import annotations

import hashlib
import re
import sys
import zipfile
from pathlib import Path

REQUIRED_FIELDS = (
    "name",
    "display_name",
    "display_name_en",
    "description",
    "description_zh",
    "description_en",
    "version",
    "author",
)

JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
JUNK_DIRS = {"__MACOSX", "__pycache__", ".git", ".pytest_cache"}
MAX_ZIP_BYTES = 3 * 1024 * 1024


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n(.*)$", text, re.DOTALL)
    if not match:
        raise ValueError("SKILL.md 缺少有效的 YAML frontmatter（--- ... ---）")
    raw_yaml, body = match.group(1), match.group(2)
    fields: dict[str, str] = {}
    for line in raw_yaml.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or line.startswith(" ") or line.startswith("-"):
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            fields[k.strip()] = v.strip().strip('"').strip("'")
    return fields, body


def validate_skill_dir(skill_dir: Path) -> dict[str, str]:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        raise FileNotFoundError(f"未找到 {skill_md}")

    content = skill_md.read_text(encoding="utf-8")
    fields, body = parse_frontmatter(content)

    missing = [f for f in REQUIRED_FIELDS if not fields.get(f)]
    if missing:
        raise ValueError(f"SKILL.md 缺少必填字段: {', '.join(missing)}")

    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", fields["name"]):
        raise ValueError(f"name 字段应为 kebab-case 小写连字符格式，当前为: {fields['name']}")

    if not re.fullmatch(r"\d+\.\d+\.\d+", fields["version"]):
        raise ValueError(f"version 字段应为三段式语义版本号（如 0.3.1），当前为: {fields['version']}")

    # Verify @references/... and inline scripts/... / templates/... paths exist
    for rel in re.findall(r"@((?:references|scripts|templates)/[A-Za-z0-9_.\-/]+)", body):
        if not (skill_dir / rel).is_file():
            raise FileNotFoundError(f"SKILL.md 引用了不存在的资源文件: {rel}")

    return fields


def build_zip(skill_dir: Path, dist_dir: Path) -> Path:
    fields = validate_skill_dir(skill_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"{fields['name']}-workbuddy-v{fields['version']}.zip"
    zip_path = dist_dir / zip_name

    entries: list[Path] = []
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(skill_dir).parts
        if any(part in JUNK_DIRS for part in rel_parts):
            continue
        if path.name in JUNK_NAMES or path.suffix == ".pyc":
            continue
        entries.append(path)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in entries:
            arcname = path.relative_to(skill_dir).as_posix()
            zf.write(path, arcname=arcname)

    # Re-open and verify archive structure
    size = zip_path.stat().st_size
    if size > MAX_ZIP_BYTES:
        raise ValueError(f"ZIP 体积超限: {size} bytes > {MAX_ZIP_BYTES} bytes")

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        if "SKILL.md" not in names:
            raise RuntimeError("校验失败：ZIP 第一层未包含 SKILL.md")
        bad = [n for n in names if n.startswith("__MACOSX") or n.endswith(".DS_Store")]
        if bad:
            raise RuntimeError(f"校验失败：ZIP 包含系统杂文件: {bad}")

    sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    print(f"[OK] 已生成 WorkBuddy 技能包: {zip_path}")
    print(f"[OK] 大小: {size:,} bytes | 文件数: {len(entries)} | SHA256: {sha256[:16]}...")
    print("[OK] 归档清单（根目录直出 SKILL.md）:")
    for n in names:
        print(f"  - {n}")
    return zip_path


def main() -> int:
    base = Path(__file__).resolve().parent
    skill_dir = base / "shixing-nightscape"
    dist_dir = base / "dist"
    try:
        build_zip(skill_dir, dist_dir)
        return 0
    except Exception as exc:
        print(f"[ERROR] 打包校验失败: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
