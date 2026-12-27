"""Manual edits use oriented, optically corrected reference pixel coordinates."""
from uuid import uuid4
import json
import cv2
import numpy as np
from . import state, masks
from .project import Problem,safe
from shixing.engine import stack, sky


def preflight(service,expected,plan_id,include=(),exclude=()):
    with service.readonly() as db:
        state.check(db,expected)
        job,data=state.latest(db)
        _,_,sel=state.choose(data,plan_id,include,exclude)
        recursive=db.execute("SELECT recursive FROM scans WHERE job=?",(job,)).fetchone()[0]
    ref=sel["reference_id"]
    meta=next(r["meta"] for r in data["manifest"]["frames"] if r["frame_id"]==ref)
    # Resolve only the selected reference here. decode verifies its content.
    # build_stack still re-verifies the entire input set.
    pathmap=service.project.work/job/"local_paths.json"
    if not pathmap.is_file() or not safe(pathmap) or pathmap.resolve()!=pathmap:
        raise Problem("STALE_PLAN","没有可用的本机路径记录，请重新扫描。")
    names=json.loads(pathmap.read_text("utf8")).get(ref,[])
    path=next((p for name,p in service.project.inputs(bool(recursive)) if name in names),None)
    if not path:
        raise Problem("STALE_PLAN","参考帧已变化，请重新扫描。")
    rgb,wb=stack.decode(path,ref,meta)
    folder=service.project.folder("c_"+uuid4().hex)
    stack.display(rgb,wb,max(float(np.percentile(rgb[::5,::5,1],80)),1e-8),folder/"reference.jpg")
    try:
        weight,_=sky.estimate(rgb[:,:,1])
        sel["boundary"]="auto"
        (folder/"support.png").write_bytes(cv2.imencode(".png",np.rint(weight*65535).astype("uint16"))[1].tobytes())
    except Problem as e:
        if e.code!="MASK_REQUIRED":
            raise
        sel["boundary"]="required"
    with service.transaction() as db:
        ui=state.check(db,expected)
        ui.update(selection=sel,canvas=folder.name)
        state.store(db,ui)


def rasterize(shape,strokes,base=None):
    h,w=shape
    def invalid():
        raise Problem("INVALID_MASK","请在参考画布上画出地平线或地景，保留连续天空。")
    if not isinstance(strokes,list) or not 1<=len(strokes)<=256:
        invalid()
    replace=any(s["mode"]=="line" for s in strokes)
    binary=np.full((h,w),255,np.uint8) if replace or base is None else base.copy()
    count=0
    for stroke in strokes:
        mode=stroke["mode"]
        points=np.asarray(stroke["points"],dtype=np.float64)
        if points.ndim!=2 or points.shape[1]!=2 or len(points)<1 or not np.isfinite(points).all():
            invalid()
        count+=len(points)
        if count>30000 or (points<0).any() or (points>=[w,h]).any():
            invalid()
        pts=np.clip(np.rint(points),0,[w-1,h-1]).astype(np.int32)
        if mode=="line":
            if len(pts)<2 or np.ptp(pts[:,0])<1:
                invalid()
            if pts[0,0]>pts[-1,0]:
                pts=pts[::-1]
            polygon=np.vstack(([0,pts[0,1]],pts,[w-1,pts[-1,1]],[w-1,h-1],[0,h-1]))
            cv2.fillPoly(binary,[polygon.astype(np.int32)],0)
        elif mode in ("land","erase"):
            size=stroke["size"]
            if type(size)!=int or not 1<=size<=512:
                invalid()
            color=255 if mode=="erase" else 0
            cv2.polylines(binary,[pts],False,color,size)
            cv2.circle(binary,tuple(pts[0]),size//2,color,-1)
        else:
            invalid()
    if binary.min()==binary.max():
        invalid()
    return cv2.imencode(".png",binary)[1].tobytes()


def confirm(service,expected,mode,strokes):
    with service.readonly() as db:
        ui=state.check(db,expected)
        sel=ui.get("selection") or {}
        if not ui.get("canvas") or not sel.get("reference_id"):
            raise Problem("STALE_STATE","请先确认选组。")
        _,data=state.latest(db)
    meta=next(r["meta"] for r in data["manifest"]["frames"] if r["frame_id"]==sel["reference_id"])
    shape=(meta["height"],meta["width"])
    if mode=="manual":
        base=None
        if sel["mask_id"]:
            old=service.project.work/(sel["mask_id"]+".png")
            masks.read(service.project.work,sel["mask_id"],sel["plan_id"],sel["reference_id"],shape)
            base=masks.parse_png(old.read_bytes(),shape)
        elif sel["boundary"]=="auto":
            path=service.project.work/ui["canvas"]/"support.png"
            if path.resolve()!=path or not safe(path):
                raise Problem("INVALID_MASK","请重新检查参考帧。")
            support=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_UNCHANGED)
            if support is None or support.shape!=shape or support.dtype!=np.uint16:
                raise Problem("INVALID_MASK","请重新检查参考帧。")
            base=np.uint8(support>=32768)*255
        png=rasterize(shape,strokes,base)
        key=masks.register(service,sel["plan_id"],png,sel["exclude_ids"],sel["include_ids"])["mask_id"]
        masks.read(service.project.work,key,sel["plan_id"],sel["reference_id"],shape)
        sel.update(mask_id=key,sky_mode="auto",boundary="manual")
    elif mode=="all_sky":
        sel.update(mask_id=None,sky_mode=mode,boundary=mode)
    else:
        raise Problem("INVALID_MASK","请明确选择标注或纯天空。")
    with service.transaction() as db:
        ui=state.check(db,expected)
        ui["selection"]=sel
        state.store(db,ui)
