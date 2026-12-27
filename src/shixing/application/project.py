"""Bound local source and write root. MCP never accepts a path."""
from pathlib import Path
import json
import os
import stat
from shixing.contracts.v01 import validate


class Problem(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


def safe(path):
    return not (path.is_symlink() or
                getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def save(path, value):
    with path.open("x", encoding="utf8") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)


class Project:
    def __init__(self, config):
        self.name = Path(config).stem
        cfg = json.loads(Path(config).read_text("utf-8-sig"))
        self.ids = {k: cfg[k] for k in ("project_id", "source_id")}
        validate("scan_folder", dict(**self.ids, request_id="init"))
        self.root = Path(cfg["source"]).resolve(strict=True)
        self.work = Path(cfg["work"]).resolve()
        self.selection = cfg.get("files")
        if not self.root.is_dir() or self.root.is_relative_to(self.work) or self.work.is_relative_to(self.root):
            raise ValueError("素材和工作目录必须相互独立")
        self.work.mkdir(exist_ok=True, parents=True)
        binding = self.work / "binding.json"
        info = dict(**self.ids, source=str(self.root))
        if not binding.exists():
            save(binding, info)
        if not safe(binding) or json.loads(binding.read_text("utf8")) != info:
            raise ValueError("工作目录已绑定其他项目")
        self.db = self.work / "jobs.sqlite3"
        if self.db.exists() and not safe(self.db):
            raise ValueError("无效数据库路径")

    def inputs(self, recursive=False):
        if self.root.resolve(strict=True) != self.root:
            raise Problem("INVALID_SOURCE", "素材根目录已变更，请重新绑定。")
        if self.selection is not None:
            names = self.selection
        else:
            names = []
            for base, dirs, files in os.walk(self.root):
                dirs[:] = [d for d in dirs if recursive and safe(Path(base)/d)]
                names.extend((Path(base)/f).relative_to(self.root).as_posix() for f in files
                             if Path(f).suffix.lower() == ".arw")
        inputs = []
        for name in sorted(names):
            p = self.root / name
            if (Path(name).is_absolute() or ".." in Path(name).parts or ":" in name
                    or p.suffix.lower() != ".arw" or not p.is_file() or not safe(p)
                    or p.resolve(strict=True) != p or not p.is_relative_to(self.root)):
                raise Problem("INVALID_SOURCE", "原片缺失或路径越界，请核对本机来源。")
            inputs.append((name, p))
        return inputs

    def folder(self, job):
        if self.work.resolve(strict=True) != self.work:
            raise ValueError("工作根目录已变更")
        out = self.work / job
        out.mkdir()
        return out
