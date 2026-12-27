"""Signed sky diagnostic. No unvalidated ground blending or publication."""
from .optics import optics, _bayer_hot_pixel_fix
import hashlib
import io
import cv2
import numpy as np
import rawpy
from shixing.engine.scan import signed, orient
from shixing.engine.sequence import run
from shixing.application.project import Problem, save
from shixing.contracts.local import uid
from shixing.qc.alignment import quality, faint_check
from shixing.adapters.review_html import write_review


def decode(path, fid, meta):
    data = path.read_bytes()
    if "f_"+hashlib.sha256(data).hexdigest() != fid:
        raise Problem("STALE_PLAN","原片已变动，请重新扫描。")
    with rawpy.imread(io.BytesIO(data)) as raw:
        dn = raw.raw_image_visible
        rgb = np.zeros((*dn.shape,3),"f")
        phase = raw.raw_colors_visible[:2,:2]
        mosaic = np.empty_like(dn,dtype="f")
        for i,j in np.ndindex(2,2):
            c=int(phase[i,j])
            mosaic[i::2,j::2]=signed(dn[i::2,j::2],raw.black_level_per_channel[c],raw.white_level)
        clean=_bayer_hot_pixel_fix(mosaic)
        meta["repaired"]=int(np.count_nonzero(clean!=mosaic))
        for i,j in np.ndindex(2,2):
            c = int(phase[i,j])
            k = b"RGB".index(raw.color_desc[c])
            rgb[i::2,j::2,k] = clean[i::2,j::2]
        kernel = np.array([[1,2,1],[2,4,2],[1,2,1]],"f")/4
        cross = np.array([[0,1,0],[1,4,1],[0,1,0]],"f")/4
        for k in range(3):
            rgb[:,:,k] = cv2.filter2D(rgb[:,:,k],-1,cross if k==1 else kernel)
        wb = np.array(raw.daylight_whitebalance[:3],"f")
        if meta["model"]!="ILCE-6400" or dn.shape[0]%2 or dn.shape[1]%2:
            raise Problem("INVALID_SOURCE","当前仅支持已验证的 ILCE-6400 Bayer ARW。")
        maps,gain=optics(io.BytesIO(data),raw,wb/wb[1],meta)
        if maps:
            rgb=cv2.remap(rgb,*maps,cv2.INTER_CUBIC,borderMode=cv2.BORDER_REFLECT_101)
        if gain is not None:
            rgb*=gain[:,:,None]
        return np.ascontiguousarray(orient(rgb,int(meta["orientation"]))), wb/wb[1]


def combine(frames, masks, progress):
    from .stream import Accumulator
    acc=Accumulator(frames[:5],masks[:5],progress)
    for frame,valid in zip(frames,masks):
        acc.add(frame,valid)
    return acc.finish()[:2]


def display(rgb, wb, scale, path):
    # Camera-space daylight approximation. Diagnostic only. No matrix/color accuracy claim.
    view = np.empty(rgb.shape,"u1")
    for i in range(0,len(rgb),128):
        sl = slice(i,i+128)
        x = rgb[sl]*wb/scale
        y = x @ np.array([.22,.70,.08],"f")
        base = np.maximum(y, 0)
        lum = np.arcsinh(1.3*base)/4.3
        chroma = cv2.GaussianBlur(x-y[:,:,None],(0,0),1.8)
        view[sl] = np.uint8(255*np.clip(lum[:,:,None]+.17*chroma/(1+base[:,:,None]),0,1))
    path.write_bytes(cv2.imencode(".jpg",view[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,96])[1].tobytes())


def build(manifest, group, plan, ids, paths, out, progress, mask_id=None,sky_mode="auto"):
    ref = plan["reference_id"] if plan["reference_id"] in ids else ids[len(ids)//2]
    meta = {r["frame_id"]:r["meta"] for r in manifest["frames"]}
    reference,daylight,master,neff,weights,records,info=run(
        ids,ref,meta,paths,out,progress,decode,plan["plan_id"],mask_id,sky_mode)
    info["calibration"]=meta[ref].get("calibration")
    info["repairs"]=[meta[k].get("repaired") for k in ids]
    np.save(out/"reference.npy",reference,allow_pickle=False)
    negative = float(np.mean(master<0)*100), int(master.size)
    qc = quality(records,negative)
    qc["checks"].append(faint_check(records))
    if info["method"]=="unresolved":
        qc["checks"][0].update(status="unknown",value=None,
            reason="缺少天空范围，匹配可能包含地景，不能确认星场配准。",
            suggested_fix="请登记黑白 PNG 蒙版并重建堆栈。")
    progress("diagnostic",0,1)
    scale = max(float(np.percentile(reference[::5,::5,1],80)),1e-8)
    display(reference,daylight,scale,out/"reference.jpg")
    display(master,daylight,scale,out/"sky.jpg")
    np.save(out/"sky_linear.npy",master,allow_pickle=False)
    np.save(out/"sum_w.npy",weights,allow_pickle=False)
    np.save(out/"n_eff.npy",neff,allow_pickle=False)
    (out/"coverage.png").write_bytes(cv2.imencode(".png",np.uint8(np.clip(neff/len(ids),0,1)*255))[1].tobytes())
    files=["sky_linear.npy","reference.npy","sum_w.npy","n_eff.npy"]
    if (out/"support.png").exists():
        files.append("support.png")
    info["digests"]={k:hashlib.sha256((out/k).read_bytes()).hexdigest() for k in files}
    save(out/"support.json",info)
    effective = uid("p",["sequence-3",plan["plan_id"],ids,ref,info])
    stack_id = uid("s",["sequence-3",effective,out.name])
    skipped = [dict(frame_id=k,reason="未纳入本次有效计划") for k in group["members"] if k not in ids]
    value = dict(stack_id=stack_id,reference_id=ref,used_ids=ids,rejected=skipped,
                 coverage_ref=out.name+"/coverage.png",qc=qc,effective_plan_id=effective)
    save(out/"stack.json", dict(result=value,support=info,registration=records,plan=plan,wb=daylight.tolist(),
         scale=scale,stage="sky_diagnostic",engine="sequence-3",review_ref=out.name+"/review.html"))
    write_review(out,dict(title="星场配准诊断 · 尚未分离地景", current="sky.jpg",original="reference.jpg",
                 coverage="coverage.png",geometry=dict(original=True),qc=qc,
                 frames=[paths[k].name + (" · 参考" if k==ref else " · 参与配准") for k in ids],
                 recipe=f"{len(ids)} 帧，参考帧与天空堆栈按同一尺度显示。相机 RGB 日光白平衡近似，覆盖图亮度为有效帧数占比。",
                 unavailable=["仅检查天空。未分离地景，地面可能重影。请在配准通过后生成自然版。"]))
    progress("diagnostic",1,1)
    if info["method"]=="unresolved":
        return value,"仅生成诊断，无法判定天空边界。请登记蒙版，或确认无地景后指定 all_sky 重建。"
    return value, "天空诊断堆栈已计算。地景未分离，不可作为成片。复核页与覆盖图同目录，文件名为 review.html。"