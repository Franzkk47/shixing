"""Transactional UI selection. Only a scan, a published head or an explicit choice advances the token."""
import json
from shixing.contracts.v01 import GROUP
from .project import Problem


def empty():
    return dict(plan_id=None, group_id=None, reference_id=None, mask_id=None,
                effective_ids=[], include_ids=[], exclude_ids=[], sky_mode="auto", boundary="none")


def load(db):
    version, data = db.execute("SELECT version,payload FROM lightbox WHERE id=1").fetchone()
    return version, json.loads(data)


def check(db, expected):
    version, ui = load(db)
    if type(expected) is not int or version != expected:
        raise Problem("STALE_STATE","灯箱选择或版本已变化，请重新查看后确认。")
    return ui


def store(db, ui):
    db.execute("UPDATE lightbox SET version=version+1,payload=? WHERE id=1",
               (json.dumps(ui, allow_nan=False),))


def on_scan(db):
    _, ui = load(db)
    ui.update(selection=empty(), canvas=None)
    store(db, ui)


def on_publish(db, revision, previous_view):
    _, ui = load(db)
    if ui.get("viewing_revision_id") == previous_view:
        ui["viewing_revision_id"] = revision
    store(db, ui)


def latest(db):
    row = db.execute("SELECT job,payload FROM scans ORDER BY rowid DESC LIMIT 1").fetchone()
    return (row[0], json.loads(row[1])) if row else (None,None)


def choose(data, plan_id, include=(), exclude=()):
    plan = next((p for p in data["plans"] if p["plan_id"]==plan_id),None) if data else None
    if not plan:
        raise Problem("STALE_PLAN","请扫描并选择有推荐计划的构图。")
    group = next(g for g in data["manifest"]["groups"] if g["group_id"]==plan["group_id"])
    add, remove = set(include), set(exclude)
    if add & remove or not (add|remove).issubset(group["members"]):
        raise Problem("CROSS_GROUP","增删帧必须属于同一构图且不重叠。")
    selected = (set(plan["ordered_ids"])|add)-remove
    ids = [k for k in group["members"] if k in selected]
    if len(ids)<3:
        raise Problem("INSUFFICIENT_FRAMES","请至少保留三帧。")
    ref = plan["reference_id"] if plan["reference_id"] in ids else ids[len(ids)//2]
    return group, plan, dict(empty(), plan_id=plan_id, group_id=group["group_id"], reference_id=ref,
                             include_ids=sorted(add), exclude_ids=sorted(remove), effective_ids=ids)


def set_version(service, expected, key, rev):
    with service.transaction() as db:
        ui = check(db,expected)
        clearing = key=="preferred_revision_id" and rev is None
        valid = (key in ("viewing_revision_id","preferred_revision_id") and isinstance(rev,str)
                 and db.execute("SELECT 1 FROM revisions WHERE rev=?", (rev,)).fetchone())
        if not (clearing or valid):
            raise Problem("UNKNOWN_REVISION","请重新选择已有版本。")
        ui[key] = rev
        store(db,ui)


def snapshot(service, db, web=False):
    version,ui = load(db)
    job,data = latest(db)
    manifest = data["manifest"] if data else {}
    groups = [{k:g[k] for k in GROUP["properties"]} for g in manifest.get("groups",[])]
    versions = []
    for row, in db.execute("SELECT payload FROM revisions ORDER BY rowid"):
        r = json.loads(row)
        item = dict(revision_id=r["rev"],stack_id=r["stack"],parent_id=r["parent"],controls=r["controls"])
        if web:
            item.update(job=r["job"],qc=r["qc"]["status"])
        versions.append(item)
    tasks = [dict(job_id=j,tool=t,state=s,stage=a,done=d,total=n,cancel_requested=bool(c))
             for j,t,s,a,d,n,c in db.execute("SELECT id,tool,state,stage,done,total,cancel FROM jobs "
                                             "WHERE state IN ('queued','running') ORDER BY rowid DESC")]
    result = dict(**service.project.ids,state_version=version,manifest_id=manifest.get("manifest_id"),
                  groups=groups,selection=ui.get("selection",empty()),tasks=tasks,versions=versions,
                  heads=[dict(stack_id=s,revision_id=r) for s,r in db.execute("SELECT stack,rev FROM heads")],
                  viewing_revision_id=ui.get("viewing_revision_id"),
                  preferred_revision_id=ui.get("preferred_revision_id"))
    # Existing projects have no UI record. The viewer initially opens the latest
    # active head; return the same default without mutating the database on read.
    if not result["viewing_revision_id"]:
        heads={h["revision_id"] for h in result["heads"]}
        result["viewing_revision_id"]=next((v["revision_id"] for v in reversed(versions)
                                            if v["revision_id"] in heads),None)
    if web:
        result.update(project_name=service.project.name,scan=job,canvas=ui.get("canvas"))
        row=db.execute("SELECT id,tool,answer FROM jobs WHERE answer IS NOT NULL ORDER BY rowid DESC LIMIT 1").fetchone()
        if row:
            reply=json.loads(row[2])
            info=reply.get("result") or {}
            result["last"]=dict(job=row[0],tool=row[1],summary=reply["summary_zh"],state=reply["state"],
                                files=[f["relative_path"] for f in info.get("files",[])],
                                aligned=info.get("geometry_match"))
    return result
