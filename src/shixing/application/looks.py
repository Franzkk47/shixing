"""Immutable display revisions. Only a successful transaction publishes a new head."""
import json
from pathlib import Path
import shutil
from hashlib import sha256
from shixing.engine.natural import develop
import cv2
import numpy as np
from .project import Problem, save, safe
from shixing.adapters.review_html import write_review
from shixing.contracts.v01 import CONTROLS
from shixing.contracts.local import uid
from shixing.engine.field import horizon, separate, paint, ground, compose
from shixing.engine.stack import decode
from shixing.qc.landscape import coverage, seam
from shixing.qc.alignment import faint_check


def digest_file(path):
    digest=sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(4*1024**2),b""):
            digest.update(block)
    return digest.hexdigest()


def asset(folder, name):
    p = folder/name
    if not safe(folder) or not safe(p) or p.resolve(strict=True)!=p:
        raise Problem("INVALID_ASSET","本地资源路径已变化。")
    return p


def revision(db, key):
    row = db.execute("SELECT payload FROM revisions WHERE rev=?", (key,)).fetchone()
    if not row:
        raise Problem("UNKNOWN_REVISION","请核对版本编号。")
    return json.loads(row[0])


def adjustment(before, after):
    changed = [k for k in CONTROLS if before["controls"][k]!=after["controls"][k]]
    return dict(revision_id=after["rev"],parent_id=after["parent"],changed_fields=changed,
                effective_controls=after["controls"],preview_ref=after["job"]+"/current.jpg",
                review_ref=after["job"]+"/review.html",qc=after["qc"])


def head(db, stack):
    row = db.execute("SELECT rev FROM heads WHERE stack=?", (stack,)).fetchone()
    return row[0] if row else None


def current_revision(db, base):
    old = revision(db,base)
    if head(db,old["stack"])!=base:
        raise Problem("REVISION_CONFLICT","版本头已改变，请先查看当前版本。")
    return old


def publish(db, pending):
    stack, expected, after, create = pending
    if head(db,stack)!=expected:
        raise Problem("REVISION_CONFLICT","版本头已改变，请先查看当前版本。")
    if create:
        db.execute("INSERT INTO revisions VALUES(?,?,?)",
                   (after["rev"],after["parent"],json.dumps(after,allow_nan=False)))
    db.execute("INSERT OR REPLACE INTO heads VALUES(?,?)",(stack,after["rev"]))


def lookup_stack(db, sid):
    for job, answer in db.execute("SELECT id,answer FROM jobs WHERE tool='build_stack' AND state='succeeded'"):
        item = json.loads(answer)["result"]
        if item["stack_id"]==sid:
            return job,item
    raise Problem("UNKNOWN_STACK","请先完成有效堆栈。")


def render(service, args, out, progress):
    project = service.project
    base = args.get("base_revision_id")
    with service.readonly() as db:
        old = current_revision(db,base) if base else None
        sid = old["stack"] if base else args["stack_id"]
        current = base if base else head(db,sid)
        if old and args["action"]!="patch":
            if args["action"]=="undo":
                target = old["parent"]
            else:
                children = [r[0] for r in db.execute("SELECT rev FROM revisions WHERE parent=?",(base,))]
                target = args.get("child_id", children[0] if len(children)==1 else None)
                if target not in children:
                    raise Problem("REVISION_CONFLICT","请指定有效的子版本编号。")
            if not target:
                raise Problem("REVISION_CONFLICT","当前已是起始版本。")
            after = revision(db,target)
            return adjustment(old,after),"已移动版本头，保留全部历史。",(sid,current,after,False)
        job, stack = lookup_stack(db,sid)
    if not any(c["name"]=="alignment" and c["status"] in ("pass","fail") for c in stack["qc"]["checks"]):
        raise Problem("MASK_REQUIRED","无法确认天空范围，请登记蒙版并重建堆栈。")
    if stack["qc"]["status"]=="fail" or any(c["status"]=="fail" for c in stack["qc"]["checks"]):
        raise Problem("QC_BLOCKED","配准未通过，请回看诊断页。")
    folder = project.work/job
    info = json.loads(asset(folder,"stack.json").read_text("utf8"))
    if info["result"]!=stack:
        raise Problem("INVALID_ASSET","堆栈索引与任务记录不一致。")
    controls = {k:args.get("controls",{}).get(k,0.) for k in CONTROLS}
    if old:
        controls = {k:max(-1,min(1,old["controls"][k]+args["delta"].get(k,0))) for k in CONTROLS}
    progress("reference",0,4)
    evidence=info.get("support",{})
    expected=uid("p",["sequence-3",info["plan"]["plan_id"],stack["used_ids"],stack["reference_id"],evidence])
    if expected!=stack["effective_plan_id"]:
        raise Problem("QC_BLOCKED","旧版或不完整堆栈，请用当前引擎重新堆栈。")
    for file,digest in evidence["digests"].items():
        if digest_file(asset(folder,file))!=digest:
            raise Problem("INVALID_ASSET","母版或蒙版指纹发生改变。")
    ref=np.load(asset(folder,"reference.npy"),mmap_mode="r",allow_pickle=False)
    progress("horizon",1,4)
    sky = np.load(asset(folder,"sky_linear.npy"),mmap_mode="r",allow_pickle=False)
    wb = np.array(info["wb"],"f")
    scale = info["scale"]
    evidence=info.get("support")
    if evidence["method"]=="unresolved":
        raise Problem("MASK_REQUIRED","请就参考帧登记黑白 PNG，重新生成带蒙版的堆栈。")
    else:
        png=asset(folder,"support.png").read_bytes()

        if evidence.get("support_sha256",sha256(png).hexdigest())!=sha256(png).hexdigest():
            raise Problem("INVALID_ASSET","天空蒙版校验失败。")
        mask=cv2.imdecode(np.frombuffer(png,"u1"),cv2.IMREAD_UNCHANGED)
        if mask is None or mask.dtype!=np.uint16 or mask.shape!=sky.shape[:2]:
            raise Problem("INVALID_ASSET","天空蒙版与母版不一致。")
        weight=mask.astype("f")/65535.
    manual=evidence["method"]=="manual-png"
    source_note="本机导入的黑白蒙版" if manual else "自动估计的天地边界"
    progress("layers",2,4)
    if ref.shape!=sky.shape or sky.shape!=(*weight.shape,3) or not (weight==1).any():
        raise Problem("QC_BLOCKED","无有效区或画幅失配。")
    cal=evidence.get("calibration")
    if evidence["method"]=="all-sky":
        source_note="明确指定全天空"
    if cal:
        def announce(image):
            raster=np.rint(image*255).astype("u1")
            (out/"preview.jpg").write_bytes(cv2.imencode(".jpg",raster[:,:,::-1])[1].tobytes())
            progress("preview",2,4)
        # effective_plan_id authenticates reference, inputs, digests, calibration and support.
        key=uid("layers",["natural-field-4.1-fixed-1",expected,scale,cal,evidence["digests"]])
        light,land,layers=develop(sky,ref,weight,cal,scale,controls,cache=service.layers,
                                  key=key,preview=announce)
    else:
        land=ground(ref,wb,scale)
        layers=separate(sky,wb,scale)
        light=paint(layers,controls)
    blend = compose(light, land, weight)
    del light
    protected = weight==0
    if not np.array_equal(blend[protected],np.clip(land[protected],0,1)):
        raise Problem("QC_BLOCKED","地面保护检查失败。")
    qc = stack["qc"]
    pct = float(protected.mean()*100)
    seam_check,edge_stats=seam(land[:,:,1],blend[:,:,1],weight)
    del land
    edge_stats["protected_fraction"]=pct/100
    coverage_stats=None
    if info.get("support"):
        neff=np.load(asset(folder,"n_eff.npy"),mmap_mode="r",allow_pickle=False)
        sums=np.load(asset(folder,"sum_w.npy"),mmap_mode="r",allow_pickle=False)
        coverage_check,coverage_stats=coverage(neff,sums,weight==1)
    save(out/"landscape.json",dict(seam=edge_stats,coverage=coverage_stats))
    if info.get("support") and not any(c["name"]=="faint_recovery" for c in qc["checks"]):
        qc["checks"].append(faint_check(info["registration"]))
    for check in qc["checks"]:
        if check["name"]=="ground_seam":
            check.update(seam_check)
            check["reason"]+=f" 单帧地景保护区占 {pct:.1f}%。"
        if check["name"]=="coverage_uniformity" and coverage_stats is not None:
            check.update(coverage_check)
        if check["name"]=="shadow_clipping_pct":
            values = np.rint(blend[weight==1]*255)
            check.update(status="warn",value=float(np.mean(values==0)*100),unit="%",sample_count=int(values.size),
                         reason="羽化区外天空，量化后零码通道比例，尚未校准阈值。",suggested_fix="检查暗天裁切。")
    if any(c["status"]=="fail" for c in qc["checks"]):
        raise Problem("QC_BLOCKED","质检未通过，已保留诊断。")
    if evidence["method"]=="all-sky":
        for check in qc["checks"]:
            if check["name"]=="ground_seam":
                check.update(reason="全天空无接缝，未测。",suggested_fix="检查四角和有效覆盖。")
    progress("review",3,4)
    rev = uid("r",[sid,base,controls,out.name])
    if not np.isfinite(blend).all():
        raise Problem("QC_BLOCKED","显示结果无效。")
    np.save(out/"display.npy",blend,allow_pickle=False)
    state = dict(display_sha256=digest_file(out/"display.npy"),
                 shape=list(blend.shape),encoding="sRGB" if cal else None,rev=rev,parent=base,stack=sid,job=out.name,root_job=old["root_job"] if old else out.name,
                 controls=controls,qc=qc)
    save(out/"recipe.json",dict(**state,schema_version="0.1",method="natural-field-4.1",software="0.3.1",effective_plan_id=stack["effective_plan_id"],horizon=evidence,
                               wb=info["wb"],scale=scale,plan=info["plan"],used_ids=stack["used_ids"],
                               reference_id=stack["reference_id"],noise=layers[-1]))
    state["recipe_sha256"]=sha256((out/"recipe.json").read_bytes()).hexdigest()
    (out/"mask.png").write_bytes(cv2.imencode(".png",np.rint(weight*255).astype("u1"))[1].tobytes())
    image = np.rint(blend*255).astype("u1")
    (out/"current.jpg").write_bytes(cv2.imencode(".jpg",image[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,97])[1].tobytes())
    shutil.copyfile(asset(folder,"reference.jpg"),out/"original.jpg")
    shutil.copyfile(asset(folder,"coverage.png"),out/"coverage.png")
    if old:
        shutil.copyfile(asset(project.work/old["job"],"current.jpg"),out/"previous.jpg")
    # Coordinates and lossless crops from the full size preview raster.
    h,w = weight.shape
    y,x = np.unravel_index(np.argmax(layers[2]*(weight==1)),weight.shape)
    crops = []
    worst=edge_stats["worst"] or dict(x=w//2,y=int(evidence["median_y"]))
    spots=[("star",x,y),("center",w//2,h//2),("horizon",worst["x"],worst["y"])]
    if coverage_stats:
        cells=coverage_stats["grid"]
        if cells:
            weakest=min(cells,key=lambda d:d["n_eff"])
            spots.append(("weakest",int((weakest["column"]+.5)*w/12),int((weakest["row"]+.5)*h/8)))

    small=cv2.resize(layers[0],(24,16),interpolation=cv2.INTER_AREA)
    usable=cv2.resize(weight,(24,16),interpolation=cv2.INTER_AREA)>.999
    if usable.any():
        ry,rx=np.unravel_index(np.argmin(np.where(usable,small,np.inf)),small.shape)
        spots.append(("dark",int((rx+.5)*w/24),int((ry+.5)*h/16)))
    for label,cx,cy in spots:
        left,top = int(np.clip(cx-240,0,w-480)),int(np.clip(cy-140,0,h-280))
        file = label+".png"
        (out/file).write_bytes(cv2.imencode(".png",image[top:top+280,left:left+480,::-1])[1].tobytes())
        crops.append(dict(file=file,x=left,y=top,width=480,height=280))
    save(out/"crops.json",crops)
    ground_note="无地景" if evidence["method"]=="all-sky" else "单张参考地景"
    write_review(out,dict(mask="mask.png",seam="horizon.png",spots=crops,title="自然星野 · 开发版",current="current.jpg",original="original.jpg",
                 previous="previous.jpg" if old else None,coverage="coverage.png",
                 geometry=dict(original=True,previous=bool(old)),qc=qc,
                 frames=[key[:14]+(" · 参考地景" if key==stack["reference_id"] else " · 天空") for key in stack["used_ids"]],
                 recipe=f"天空 {len(stack['used_ids'])} 帧。{ground_note}，日光白平衡，镜头与天空背景校正。天空暗度 {controls['sky_darkness']:+.2f}，冷暖 {controls['sky_coolness']:+.2f}，星层强度 {controls['star_prominence']:+.2f}。",
                 unavailable=[source_note+"，请核对地平线与细小物体。请根据未测项复核后选择版本导出。"]))
    progress("review",4,4)
    value = adjustment(old,state) if old else dict(revision_id=rev,recipe_ref=out.name+"/recipe.json",
                preview_ref=out.name+"/current.jpg",crops_ref=out.name+"/crops.json",
                review_ref=out.name+"/review.html",qc=qc)
    return value,"已生成自然星野开发版。"+source_note+"需复核。",(sid,current,state,True)
def deliver(service, name, args, out):
    """Compare immutable versions or export the exact recipe. Preview pixels stay local."""
    from hashlib import sha256
    root = service.project.work
    with service.readonly() as db:
        right = revision(db,args.get("revision_id") or args["right_id"])
        _, stack = lookup_stack(db,right["stack"])
        original = args.get("left_id")==stack["reference_id"]
        if name=="compare_versions" and not original:
            left = revision(db,args["left_id"])
    folder = root/right["job"]
    if name=="export_master":
        from shixing.engine.encoding import export
        if "recipe" in args["formats"]:
            meta=json.loads(asset(folder,"recipe.json").read_text("utf8"))
            mask=meta.get("horizon",{})
            if mask.get("method")=="manual-png":
                png=asset(root,mask["mask_id"]+".png").read_bytes()
                if sha256(png).hexdigest()!=mask["sha256"]:
                    raise Problem("INVALID_ASSET","登记蒙版已变更。")
                (out/"sky.png").write_bytes(png)
        return export(right,folder,out,args["formats"],asset)
    aligned = original or left["stack"]==right["stack"]
    unavailable = [] if aligned else ["版本来自不同母版，缺少几何映射，仅并排显示。"]
    copy = asset(folder,"original.jpg") if original else asset(root/left["job"],"current.jpg")
    shutil.copyfile(copy,out/"left.jpg")
    shutil.copyfile(asset(folder,"current.jpg"),out/"right.jpg")
    shutil.copyfile(asset(folder,"coverage.png"),out/"coverage.png")
    deltas = []
    if aligned and not original:
        before = {c["name"]:c for c in left["qc"]["checks"]}
        for c in right["qc"]["checks"]:
            b = before.get(c["name"])
            if b and c["unit"]==b["unit"] and None not in (b["value"],c["value"]):
                deltas.append(dict(name=c["name"],delta=c["value"]-b["value"],unit=c["unit"]))
    if original:
        unavailable.append("原片无同口径的成片质检值。")
    write_review(out,dict(title="指定版本对照",current="right.jpg",view=args.get("view"),
                 original="left.jpg" if original else None,previous=None if original else "left.jpg",
                 geometry=dict(previous=aligned,original=aligned),qc=right["qc"],coverage="coverage.png",
                 recipe="左侧 "+args["left_id"]+"　右侧 "+args["right_id"],frames=stack["used_ids"],
                 unavailable=unavailable))
    refs = []
    if aligned:
        points = json.loads(asset(folder,"crops.json").read_text("utf8"))
        for side in ("left","right"):
            image = cv2.imdecode(np.fromfile(out/(side+".jpg"),dtype="u1"),cv2.IMREAD_COLOR)
            for n,pt in enumerate(points):
                x,y = pt["x"],pt["y"]
                crop = image[y:y+pt["height"],x:x+pt["width"]]
                file = f"{side}-{n}.png"
                (out/file).write_bytes(cv2.imencode(".png",crop)[1].tobytes())
                refs.append(out.name+"/"+file)
    return dict(review_ref=out.name+"/review.html",crop_refs=refs,geometry_match=aligned,
                metrics_delta=deltas,unavailable=unavailable),"已生成指定版本对照，未移动版本头。"

