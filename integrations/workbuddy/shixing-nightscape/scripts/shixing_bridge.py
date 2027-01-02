#!/usr/bin/env python3
"""Zero-dependency bridge for invoking the local Shixing CLI from WorkBuddy Skills."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_URL = "https://github.com/Franzkk47/shixing"


def _has_repo_layout(path: Path) -> bool:
    return (path / "pyproject.toml").is_file() and (path / "src" / "shixing").is_dir()


def _iter_repo_roots(start: Path) -> list[Path]:
    """Find local shixing source trees near start (itself, ancestors, and nearby sibling dirs)."""
    roots: list[Path] = []
    seen: set[str] = set()
    current = start.resolve()
    for depth, parent in enumerate((current, *current.parents)):
        if depth > 6:
            break
        candidates = [parent]
        # Installed skills live under ~/.workbuddy/skills while the repo may sit in a
        # sibling folder of the workspace root (e.g. 拾星StarFlow/shixing4), so inspect
        # nearby child directories too.
        if depth <= 2:
            try:
                candidates.extend(sorted(p for p in parent.iterdir() if p.is_dir()))
            except OSError:
                pass
        for cand in candidates:
            key = str(cand).lower() if os.name == "nt" else str(cand)
            if key in seen:
                continue
            seen.add(key)
            if _has_repo_layout(cand):
                roots.append(cand)
    return roots


def _candidate_pythons(explicit: str | None) -> list[Path]:
    candidates: list[Path] = []
    seen: set[str] = set()

    def add(path: Path | str | None) -> None:
        if not path:
            return
        p = Path(path).expanduser()
        key = str(p).lower() if os.name == "nt" else str(p)
        if key not in seen:
            seen.add(key)
            candidates.append(p)

    add(explicit)
    add(os.environ.get("SHIXING_PYTHON"))

    shixing_home = os.environ.get("SHIXING_HOME")
    if shixing_home:
        home = Path(shixing_home).expanduser()
        add(home / ".venv" / "Scripts" / "python.exe")
        add(home / ".venv" / "bin" / "python")

    # Detect the local shixing repo both when running inside it and when the skill has
    # been copied to ~/.workbuddy/skills/.
    here = Path(__file__).resolve()
    repo_roots: list[Path] = []
    for start in (here.parent, Path.cwd()):
        for root in _iter_repo_roots(start):
            if root not in repo_roots:
                repo_roots.append(root)
    for root in repo_roots:
        add(root / ".venv" / "Scripts" / "python.exe")
        add(root / ".venv" / "bin" / "python")

    cwd = Path.cwd()
    add(cwd / ".venv" / "Scripts" / "python.exe")
    add(cwd / ".venv" / "bin" / "python")

    shixing_bin = shutil.which("shixing")
    if shixing_bin:
        bin_dir = Path(shixing_bin).resolve().parent
        add(bin_dir / ("python.exe" if os.name == "nt" else "python"))

    add(sys.executable)
    return candidates


def _probe_python(python_path: Path) -> dict | None:
    if not python_path.is_file():
        return None
    code = (
        "import json, importlib.util, sys; "
        "has_pkg = importlib.util.find_spec('shixing') is not None; "
        "has_compute = all(importlib.util.find_spec(m) is not None for m in ('numpy','rawpy','cv2','scipy')); "
        "print(json.dumps({'python': sys.executable, 'version': sys.version.split()[0], "
        "'has_shixing': has_pkg, 'has_compute': has_compute}))"
    )
    try:
        proc = subprocess.run(
            [str(python_path), "-I", "-c", code],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        info = json.loads(proc.stdout.strip().splitlines()[-1])
    except json.JSONDecodeError:
        return None
    if info.get("has_shixing"):
        return info
    return None


def resolve_runtime(explicit_python: str | None) -> tuple[dict | None, list[str]]:
    checked: list[str] = []
    for cand in _candidate_pythons(explicit_python):
        checked.append(str(cand))
        info = _probe_python(cand)
        if info is not None:
            return info, checked
    return None, checked


def cmd_doctor(args: argparse.Namespace) -> int:
    info, checked = resolve_runtime(args.python)
    if info is None:
        payload = {
            "ok": False,
            "code": "SHIXING_NOT_FOUND",
            "message": "未在本机找到可用的拾星（shixing）Python 环境。",
            "checked_candidates": checked,
            "next_steps": [
                f"从 {REPO_URL} 获取源码并按 references/setup-guide.md 创建虚拟环境安装 .[compute]",
                "设置环境变量 SHIXING_PYTHON 指向 .venv 中的 python 可执行文件，或传入 --python 参数",
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    payload = {
        "ok": True,
        "python": info["python"],
        "python_version": info["version"],
        "has_shixing": info["has_shixing"],
        "has_compute_deps": info["has_compute"],
        "warning": None if info["has_compute"] else "检测到 shixing 包但缺少计算依赖（numpy/rawpy/cv2/scipy），请执行 pip install \".[compute]\"",
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    info, _ = resolve_runtime(args.python)
    if info is None:
        return cmd_doctor(args)

    project_path = Path(args.project).expanduser()
    work_path = Path(args.work).expanduser() if args.work else project_path.with_suffix(".work")
    cmd = [
        info["python"],
        "-I",
        "-B",
        "-X",
        "utf8",
        "-m",
        "shixing.adapters.start",
        str(project_path),
        "init",
        str(Path(args.source).expanduser()),
        "--work",
        str(work_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    output = {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "project": str(project_path),
        "work": str(work_path),
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return proc.returncode


def cmd_run(args: argparse.Namespace) -> int:
    info, _ = resolve_runtime(args.python)
    if info is None:
        return cmd_doctor(args)

    extra = list(args.cli_args)
    if extra and extra[0] == "--":
        extra = extra[1:]
    if not extra:
        print(
            json.dumps(
                {"ok": False, "code": "MISSING_ACTION", "message": "请提供拾星 CLI 子命令，例如 get_project_state 或 scan"},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    cmd = [
        info["python"],
        "-I",
        "-B",
        "-X",
        "utf8",
        "-m",
        "shixing.adapters.cli",
        str(Path(args.project).expanduser()),
        *extra,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.stderr.strip():
        print(proc.stderr.strip(), file=sys.stderr)
    return proc.returncode


def cmd_lightbox_cmd(args: argparse.Namespace) -> int:
    info, _ = resolve_runtime(args.python)
    if info is None:
        return cmd_doctor(args)

    project_str = str(Path(args.project).expanduser())
    py = info["python"]
    if os.name == "nt":
        launch = f'& "{py}" -I -m shixing.adapters.start "{project_str}" lightbox'
    else:
        launch = f'"{py}" -I -m shixing.adapters.start "{project_str}" lightbox'
    payload = {
        "ok": True,
        "command": launch,
        "note": "请在独立终端窗口运行上述命令以保持审片灯箱在线，灯箱 URL 含本机会话凭证，请勿公开分享。",
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WorkBuddy bridge for local Shixing nightscape CLI.")
    parser.add_argument("--python", help="Explicit path to the Shixing virtual environment Python executable.")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_doc = sub.add_parser("doctor", help="Check local Shixing installation and compute dependencies.")
    p_doc.set_defaults(func=cmd_doctor)

    p_init = sub.add_parser("init", help="Initialize a new Shixing project JSON and work directory.")
    p_init.add_argument("--project", required=True, help="Target project JSON path (outside source folder).")
    p_init.add_argument("--source", required=True, help="Read-only folder containing nightscape ARW files.")
    p_init.add_argument("--work", help="Work directory path (defaults to <project>.work).")
    p_init.set_defaults(func=cmd_init)

    p_run = sub.add_parser("run", help="Forward a subcommand to shixing.adapters.cli.")
    p_run.add_argument("--project", required=True, help="Path to existing Shixing project JSON.")
    p_run.add_argument("cli_args", nargs=argparse.REMAINDER, help="Subcommand and flags for shixing.adapters.cli.")
    p_run.set_defaults(func=cmd_run)

    p_lb = sub.add_parser("lightbox-cmd", help="Print the local command to start the review lightbox.")
    p_lb.add_argument("--project", required=True, help="Path to existing Shixing project JSON.")
    p_lb.set_defaults(func=cmd_lightbox_cmd)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
