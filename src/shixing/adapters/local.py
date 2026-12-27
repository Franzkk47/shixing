"""Local-only project binding and CLI orchestration of the local operations."""
from pathlib import Path
import json
import sys
from uuid import uuid4
from shixing.application.project import save, Project, Problem
from shixing.contracts.local import uid


def bind(config,source,work):
    root=Path(source).resolve(strict=True)
    directory=Path(work).resolve()
    config=Path(config).resolve()
    if (not root.is_dir() or root.is_relative_to(directory) or directory.is_relative_to(root)
            or config.is_relative_to(root) or config.exists()):
        raise Problem("INVALID_SOURCE","选用独立的工作目录和新的配置路径，均须位于原片目录之外。")
    if config.with_name(config.stem+".mcp.json").exists() or (directory/"binding.json").exists():
        raise Problem("INVALID_SOURCE","配置或工作空间已存在，请打开原配置或另选新目录。")
    config.parent.mkdir(parents=True,exist_ok=True)
    save(config,dict(project_id=uid("p",str(root)),source_id="raw",source=str(root),work=str(directory)))
    project=Project(config)
    return dict(**project.ids,config=str(config),client=str(client_config(config)))


def client_config(config):
    config=Path(config).resolve(strict=True)
    project=Project(config)
    if config.is_relative_to(project.root):
        raise Problem("INVALID_SOURCE","请将项目配置移至原片目录之外。")
    spec=dict(mcpServers=dict(shixing=dict(command=sys.executable,
        args=["-I","-B","-X","utf8","-m","shixing.adapters.cli",str(config),"serve"])))
    for suffix in (".mcp.json",".lightbox.mcp.json","."+uuid4().hex[:8]+".mcp.json"):
        target=config.with_name(config.stem+suffix)
        if not target.exists():
            save(target,spec)
            return target
        if target.is_file() and not target.is_symlink():
            try:
                if json.loads(target.read_text("utf-8-sig"))==spec:
                    return target
            except (ValueError,OSError):
                pass
    raise Problem("INVALID_SOURCE","请检查配置目录。")


def history(service):
    with service.readonly() as db:
        heads=dict(db.execute("select stack,rev from heads"))
        entries=[json.loads(r[0]) for r in db.execute("select payload from revisions order by rowid")]
    return dict(heads=heads,versions=[dict(revision_id=r["rev"],stack_id=r["stack"],
        parent=r["parent"],controls=r["controls"],review_ref=r["job"]+"/review.html") for r in entries])


async def develop(service,wait,ns):
    async def call(tool,**kw):
        r=await wait(service,tool,dict(project_id=service.project.ids["project_id"],request_id=uuid4().hex,**kw))
        if r["state"]!="succeeded":
            raise Problem((r["error"] or {}).get("code","CANCELLED"),r["summary_zh"])
        return r["result"]
    opts=dict(ns.params)
    plan=ns.id
    controls=opts.pop("controls",{})
    if ns.action=="replay":
        recipe=json.loads(Path(ns.id).read_text("utf-8-sig"))
        if recipe["method"]!="natural-field-4.1":
            raise Problem("INVALID_RECIPE","此版本无法复跑该配方。")
        await call("scan_folder",source_id=service.project.ids["source_id"],recursive=ns.recursive)
        with service.readonly() as db:
            data=json.loads(db.execute("select payload from scans order by rowid desc limit 1").fetchone()[0])
        selected=recipe["used_ids"]
        group=next((g for g in data["manifest"]["groups"] if set(selected)<=set(g["members"])),None)
        if not group or not group["plan_id"] or recipe["plan"]["manifest_id"]!=data["manifest"]["manifest_id"]:
            raise Problem("STALE_PLAN","原片指纹、构图或可用计划发生变化。")
        plan=group["plan_id"]
        orig=next(p for p in data["plans"] if p["plan_id"]==plan)
        opts=dict(include_ids=selected,exclude_ids=[k for k in group["members"] if k not in selected])
        actual=[k for k in group["members"] if k in selected]
        ref=orig["reference_id"] if orig["reference_id"] in selected else actual[len(actual)//2]
        if ref!=recipe["reference_id"] or actual!=selected:
            raise Problem("STALE_PLAN","参考帧或顺序变化，请重新选片。")
        horizon=recipe["horizon"]
        if horizon["method"]=="all-sky":
            opts.update(sky_mode="all_sky")
        if horizon["method"]=="manual-png":
            from shixing.application.masks import register
            from hashlib import sha256
            file=Path(ns.png) if ns.png else Path(ns.id).with_name("sky.png")
            if not file.exists() or sha256(file.read_bytes()).hexdigest()!=horizon["sha256"]:
                raise Problem("STALE_MASK","请用 --png 提供原始辅助蒙版。")
            opts.update(mask_id=register(service,plan,file,opts["exclude_ids"],selected)["mask_id"])
        controls=recipe["controls"]
    stack=await call("build_stack",plan_id=plan,**opts)
    if stack["qc"]["status"]=="fail":
        raise Problem("QC_BLOCKED","配准未通过。检查 "+stack["coverage_ref"].split("/")[0]+"/review.html")
    rev=await call("render_look",stack_id=stack["stack_id"],controls=controls)
    export=await call("export_master",revision_id=rev["revision_id"],formats=["jpg","tiff16","recipe"])
    return dict(stack_id=stack["stack_id"],revision_id=rev["revision_id"],review_ref=rev["review_ref"],**export)
