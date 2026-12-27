"""Persistent requests, restart detection and cooperative cancellation."""
import asyncio
from contextlib import contextmanager
from functools import partial
import hashlib
import json
import os
import shutil
import sqlite3
from uuid import uuid4

from shixing.adapters.scan_report import report, thumbnail
from shixing.contracts.local import canonical, uid, ENGINE, VERSION
from shixing.contracts.v01 import GROUP, validate
from shixing.engine.scan import analyze
from . import space, state
from .project import Problem, save


def result(state, message, job=None, value=None, code=None):
    error = dict(code=code, suggested_fix=message, retryable=code in ("INTERRUPTED", "READ_FAILED")) if code else None
    return dict(schema_version=VERSION, state=state, summary_zh=message, job_id=job, result=value, error=error)


@contextmanager
def lease(path):
    # An OS lock disappears on crash. A different CLI or MCP process can still poll.
    with path.open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Service:
    def __init__(self, project):
        self.project = project
        self.tasks = set()
        from shixing.engine.natural import LayerCache
        self.layers = LayerCache()
        with self.transaction() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS requests (rid TEXT PRIMARY KEY, args TEXT, reply TEXT);
              CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, tool TEXT, state TEXT, stage TEXT,
                  done INTEGER, total INTEGER, cancel INTEGER DEFAULT 0, answer TEXT);
              CREATE TABLE IF NOT EXISTS scans (job TEXT PRIMARY KEY, recursive INTEGER, payload TEXT);
              CREATE TABLE IF NOT EXISTS revisions (rev TEXT PRIMARY KEY, parent TEXT, payload TEXT);
              CREATE TABLE IF NOT EXISTS lightbox (id INTEGER PRIMARY KEY,version INTEGER,payload TEXT);
              INSERT OR IGNORE INTO lightbox VALUES(1,0,'{}');
              CREATE TABLE IF NOT EXISTS heads (stack TEXT PRIMARY KEY, rev TEXT);
            """)
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("SELECT id FROM jobs WHERE state IN ('queued','running')").fetchall():
                job = row[0]
                try:
                    with lease(project.work / (job+".lock")):
                        self.finish(db, job, result("failed", "上次进程已中断，请核对后以新请求重试。", job, code="INTERRUPTED"))
                except OSError:
                    pass

    @contextmanager
    def readonly(self):
        db = sqlite3.connect(self.project.db.as_uri()+"?mode=ro",uri=True,timeout=15,isolation_level=None)
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.project.db, timeout=15, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()

    def finish(self, db, job, reply):
        db.execute("UPDATE jobs SET state=?,stage=?,answer=? WHERE id=?",
                   (reply["state"], reply["state"], canonical(reply), job))

    def poll(self, db, args):
        job = args["job_id"]
        row = db.execute("SELECT state,stage,done,total,answer FROM jobs WHERE id=?", (job,)).fetchone()
        if not row:
            raise Problem("UNKNOWN_JOB", "请核对当前项目的任务编号。")
        state, stage, done, total, answer = row
        if not answer and args["action"] == "cancel":
            db.execute("UPDATE jobs SET cancel=1 WHERE id=?", (job,))
            msg = "已请求取消，请继续查询终态。"
        else:
            msg = "任务尚未结束。"
        return dict(json.loads(answer) if answer else result(state, msg, job),
                    stage=stage, done=done, total=total)

    async def execute(self, name, arguments):
        args = dict(arguments)
        validate(name, args)
        def fail(code, message):
            extra = dict(stage=None, done=None, total=None) if name == "job_control" else {}
            return dict(result("failed", message, code=code), **extra)
        if args["project_id"] != self.project.ids["project_id"]:
            return fail("UNKNOWN_PROJECT", "请核对启动时绑定的项目。")
        if name == "scan_folder":
            args.setdefault("recursive", False)
        if name=="get_project_state":
            with self.readonly() as db:
                return result("succeeded","已读取本机选择与任务状态。",value=state.snapshot(self,db))
        signature = canonical([name, args])
        read = name == "job_control" and args["action"] == "get"
        rid = args.get("request_id")
        with (self.readonly() if read else self.transaction()) as db:
            if not read:
                existing = db.execute("SELECT args,reply FROM requests WHERE rid=?", (rid,)).fetchone()
                if existing:
                    return json.loads(existing[1]) if existing[0] == signature else fail(
                        "REQUEST_CONFLICT", "请求编号已用于其他参数，请换用新编号。")
            try:
                if "state_version" in args:
                    current=state.check(db,args["state_version"])
                    selected=current.get("selection",{})
                    if name=="build_stack" and selected.get("plan_id")==args["plan_id"]:
                        for key in ("include_ids","exclude_ids"):
                            if key in args and set(args[key])!=set(selected[key]):
                                raise Problem("STALE_STATE","增删帧与灯箱选择冲突，请先在灯箱确认。")
                            args[key]=selected[key]
                        if selected["mask_id"]:
                            if args.get("sky_mode")=="all_sky" or args.get("mask_id",selected["mask_id"])!=selected["mask_id"]:
                                raise Problem("STALE_STATE","蒙版与灯箱选择冲突，请重新确认。")
                            args["mask_id"]=selected["mask_id"]
                        if selected["sky_mode"]=="all_sky":
                            if args.get("mask_id") or args.get("sky_mode","all_sky")!="all_sky":
                                raise Problem("STALE_STATE","灯箱已确认纯天空，请重新确认。")
                            args["sky_mode"]="all_sky"
                if name == "job_control":
                    reply = self.poll(db, args)
                elif name in ("scan_folder", "build_stack", "render_look", "adjust_look", "compare_versions", "export_master"):
                    if name == "scan_folder" and args["source_id"] != self.project.ids["source_id"]:
                        raise Problem("UNKNOWN_SOURCE", "请核对绑定的素材来源。")
                    if name == "adjust_look":
                        from .looks import current_revision
                        current_revision(db,args["base_revision_id"])
                    if name in ("build_stack","render_look","adjust_look","export_master") and db.execute(
                        "SELECT 1 FROM jobs WHERE tool IN ('build_stack','render_look','adjust_look','export_master') AND state IN ('queued','running')"
                    ).fetchone():
                        raise Problem("PROJECT_BUSY","本项目已有图像任务运行，请等它结束后换新请求编号。")
                    job = "j_" + uuid4().hex
                    guard = lease(self.project.work / (job+".lock"))
                    guard.__enter__()
                    db.execute("INSERT INTO jobs(id,tool,state,stage) VALUES(?,?,'queued','queued')", (job, name))
                    reply = result("queued", "已排队，请按任务编号查询。", job)
                    token, ui = state.load(db)
                    task = asyncio.create_task(asyncio.to_thread(self.run, job, name, args, guard,
                        token,ui.get("viewing_revision_id")))
                    self.tasks.add(task)
                    task.add_done_callback(self.tasks.discard)
                else:
                    raise Problem("BACKEND_UNAVAILABLE", "该操作尚未通过实拍验证，未执行。")
            except Problem as e:
                reply = fail(e.code, e.message)
            validate(name, reply, response=True)
            if not read:
                db.execute("INSERT INTO requests VALUES(?,?,?)", (rid, signature, canonical(reply)))
            return reply

    def run(self, job, name, args, guard, token, previous_view):
        def progress(stage, done, total):
            with self.transaction() as db:
                if db.execute("SELECT cancel FROM jobs WHERE id=?", (job,)).fetchone()[0]:
                    raise Problem("CANCELLED", "任务已取消。")
                db.execute("UPDATE jobs SET state='running',stage=?,done=?,total=? WHERE id=?",
                           (stage, done, total, job))
        scan = pending = None
        try:
            try:
                progress("start", 0, None)
                out = self.project.folder(job)
                if name == "scan_folder":
                    inputs = self.project.inputs(args["recursive"])
                    manifest, plans, paths = analyze(inputs, progress, preview=partial(thumbnail, out))
                    save(out/"manifest.json", manifest)
                    save(out/"plans.json", plans)
                    save(out/"local_paths.json", paths)
                    report(out, manifest, paths)
                    record = dict(manifest=manifest, plans=plans)
                    try:
                        record["space"] = space.estimate(inputs, record)
                    except OSError:
                        record["space"] = None
                    scan = (job, args["recursive"], canonical(record))
                    groups = [{k: g[k] for k in GROUP["properties"]} for g in manifest["groups"]]
                    value = dict(manifest_id=manifest["manifest_id"], groups=groups,
                                 review_ref=job+"/review.html", frames_ref=job+"/manifest.json")
                    message = f"只读扫描完成，共 {len(groups)} 组，{len(plans)} 个可用计划。未执行堆栈。"
                    message += space.describe(record["space"], shutil.disk_usage(self.project.work).free)
                elif name == "build_stack":
                    value, message = self.build(args, out, progress)
                elif name in ("compare_versions","export_master"):
                    from .looks import deliver
                    value,message = deliver(self,name,args,out)
                else:
                    from .looks import render
                    value,message,pending = render(self,args,out,progress)
                reply = result("succeeded", message, job, value)
                validate(name, reply, response=True)
            except Problem as exc:
                reply = (result("cancelled", exc.message, job) if exc.code == "CANCELLED" else
                         result("failed", exc.message, job, code=exc.code))
            except OSError:
                reply = result("failed", "请检查素材、磁盘和工作目录权限。", job, code="READ_FAILED")
            except Exception as exc:
                reply = result("failed", "本机计算异常，请核查本地诊断记录。", job, code="BACKEND_ERROR")
                import traceback
                (self.project.work / (job+".log")).write_text(traceback.format_exc(), "utf8")
            with self.transaction() as db:
                if db.execute("SELECT cancel FROM jobs WHERE id=?", (job,)).fetchone()[0]:
                    reply = result("cancelled", "任务已取消，未发布结果。", job)
                if name=="build_stack" and reply["state"]!="cancelled" and state.load(db)[0]==token:
                    if reply["state"]=="succeeded" or (reply.get("error") or {}).get("code")=="MASK_REQUIRED":
                        _,ui=state.load(db)
                        _,data=state.latest(db)
                        _,_,selection=state.choose(data,args["plan_id"],args.get("include_ids",()),args.get("exclude_ids",()))
                        method="required" if reply["state"]=="failed" else (
                            "manual" if args.get("mask_id") else args.get("sky_mode","auto"))
                        selection.update(mask_id=args.get("mask_id"),sky_mode=args.get("sky_mode","auto"),boundary=method)
                        ui.update(selection=selection,canvas=job)
                        state.store(db,ui)
                if scan and reply["state"] == "succeeded":
                    state.on_scan(db)
                    db.execute("INSERT INTO scans VALUES(?,?,?)", scan)
                if pending and reply["state"]=="succeeded":
                    from .looks import publish
                    try:
                        publish(db,pending)
                        state.on_publish(db,pending[2]["rev"],previous_view)
                    except Problem as exc:
                        reply = result("failed",exc.message,job,code=exc.code)
                self.finish(db, job, reply)
        finally:
            guard.__exit__(None, None, None)

    def resolve(self, args, progress):
        with self.readonly() as db:
            row = db.execute("SELECT recursive,payload FROM scans ORDER BY rowid DESC LIMIT 1").fetchone()
        if not row:
            raise Problem("STALE_PLAN", "请先扫描并选择有效计划。")
        data = json.loads(row[1])
        group,plan,selection=state.choose(data,args["plan_id"],args.get("include_ids",()),args.get("exclude_ids",()))
        if plan["engine"] != ENGINE:
            raise Problem("STALE_PLAN","请重新扫描。")
        ids=selection["effective_ids"]
        inputs = self.project.inputs(bool(row[0]))
        paths = {}
        for i, (_, path) in enumerate(inputs):
            progress("verify", i, len(inputs))
            paths["f_"+hashlib.sha256(path.read_bytes()).hexdigest()] = path
        if uid("m", [ENGINE, sorted(paths)]) != plan["manifest_id"]:
            raise Problem("STALE_PLAN", "输入内容已经变化，请重新扫描。")
        return data["manifest"], group, plan, ids, paths

    def build(self, args, out, progress):
        inputs = self.resolve(args, progress)
        from shixing.engine.stack import build
        return build(*inputs, out, progress, mask_id=args.get("mask_id"), sky_mode=args.get("sky_mode","auto"))
