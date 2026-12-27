"""Only local adapters import masks. A mask ID binds pixels, plan and oriented reference."""
import io
import hashlib
import re
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from .project import Problem, safe
from shixing.contracts.local import uid


def parse_png(data, shape):
    try:
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            if im.size != (shape[1],shape[0]):
                raise Problem("MASK_GEOMETRY", "蒙版尺寸必须与校正方向后的参考帧完全一致。")
            if (im.mode not in ("1","L","RGB") or im.is_animated or
                    im.getexif().get(274,1)!=1 or "transparency" in im.info):
                raise ValueError
            pixels = np.asarray(im)
            if im.mode=="RGB":
                if not (np.array_equal(pixels[:,:,0],pixels[:,:,1]) and
                        np.array_equal(pixels[:,:,0],pixels[:,:,2])):
                    raise ValueError
                pixels = pixels[:,:,0]
            if im.mode=="1":
                pixels = pixels.astype("u1")*255
            if not ((pixels==0)|(pixels==255)).all() or pixels.min()==pixels.max():
                raise ValueError
            return np.ascontiguousarray(pixels)
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise Problem("INVALID_MASK","请提供无透明通道、只有纯黑与纯白的单帧 PNG，白天黑地。") from None


def identity(plan_id, ref, data):
    return uid("mask",["sequence-3",plan_id,ref,hashlib.sha256(data).hexdigest()])


def register(service, plan_id, path, exclude=(), include=()):
    manifest,_,plan,ids,_ = service.resolve(dict(plan_id=plan_id,exclude_ids=exclude,include_ids=include),lambda *a:None)
    ref = plan["reference_id"] if plan["reference_id"] in ids else ids[len(ids)//2]
    frames=manifest["frames"]
    meta=next(r["meta"] for r in frames if r["frame_id"]==ref)
    if isinstance(path,bytes):
        data=path
    else:
        path=Path(path)
        if not path.is_file() or not safe(path) or path.stat().st_size>64*1024**2:
            raise Problem("INVALID_MASK","请选择本机有效的 PNG 文件。")
        data=path.read_bytes()
    parse_png(data,(meta["height"],meta["width"]))
    key=identity(plan_id,ref,data)
    dest=service.project.work/(key+".png")
    if dest.exists():
        if not safe(dest) or dest.read_bytes()!=data:
            raise Problem("INVALID_MASK","本机蒙版记录已变更。")
    else:
        with dest.open("xb") as f:
            f.write(data)
    return dict(mask_id=key,reference_id=ref,plan_id=plan_id)


def read(root,key,plan_id,ref,shape):
    if not re.fullmatch(r"mask_[0-9a-f]{32}",key):
        raise Problem("INVALID_MASK","请提供本项目登记的蒙版编号。")
    p=root/(key+".png")
    if not p.is_file() or not safe(p) or p.stat().st_size>64*1024**2:
        raise Problem("INVALID_MASK","蒙版资源不可用。")
    data=p.read_bytes()
    if identity(plan_id,ref,data)!=key:
        raise Problem("STALE_MASK","蒙版与当前计划或参考帧不符，请重新登记。")
    binary=parse_png(data,shape)
    # Feather entirely inside the sky. Every black pixel stays on the reference.
    dist=cv2.distanceTransform(binary,cv2.DIST_L2,5)
    t=np.clip((dist-2)/max(4,round(min(shape)*.004)),0,1)
    if t.max()<1:
        raise Problem("INVALID_MASK","连续天空区域过小。")
    return t*t*(3-2*t), dict(method="manual-png",mask_id=key,
        sha256=hashlib.sha256(data).hexdigest(),median_y=float(np.median((binary>0).sum(0))))