"""Registration and accumulation for one bounded, fixed-tripod sequence."""
import hashlib
import cv2
import numpy as np
from scipy.spatial import cKDTree
from .registration import stars,split,fit,remap,measure
from .sky import estimate
from .stream import order, Accumulator
from shixing.application.masks import read
from shixing.application.project import Problem


def run(ids,ref,meta,paths,out,progress,decode,plan_id,mask_id,sky_mode="auto"):
    records,frames,masks=[],[],[]
    schedule=order(ids,ref)
    seed_count=min(5,len(ids))
    for i,key in enumerate(schedule):
        progress("registration",i,len(ids))
        rgb,wb=decode(paths[key],key,meta[key])
        if i==0:
            daylight=wb
            reference=rgb
            shape=rgb.shape[:2]
            flat=None
            cal=meta[key].get("calibration")
            if cal and cal["vignette"]:
                from .optics import build_sony_lens_maps
                from .scan import orient
                h,w=shape
                sensor=shape[::-1] if int(cal["orientation"])>=5 else shape
                gain=build_sony_lens_maps(*sensor,cal["distortion"],cal["vignette"])[1]
                flat=cv2.resize(orient(gain,int(cal["orientation"])),(w//2,h//2),interpolation=cv2.INTER_AREA)
            if sky_mode=="all_sky":
                weight=np.ones(shape,"f")
                info=dict(method="all-sky",median_y=shape[0]//2)
            elif mask_id:
                weight,info=read(out.parent,mask_id,plan_id,ref,shape)
            else:
                try:
                    weight,info=estimate(rgb[:,:,1])
                except Problem as problem:
                    if problem.code != "MASK_REQUIRED":
                        raise
                    from .stack import display
                    display(rgb,wb,max(float(np.percentile(rgb[::5,::5,1],80)),1e-8),out/"reference.jpg")
                    raise Problem("MASK_REQUIRED","尚未堆栈。请在灯箱标注天地边界，或明确确认纯天空后重试。") from None
            sky=weight==1 if weight is not None else None
            if weight is not None:
                png=cv2.imencode(".png",np.rint(weight*65535).astype("uint16"))[1].tobytes()
                (out/"support.png").write_bytes(png)
                info["support_sha256"]=hashlib.sha256(png).hexdigest()
            del weight
            # Select both strata BEFORE fitting. The secondary sample is reported separately.
            catalog=stars(rgb[:,:,1],sky=sky,flat=flat,snr=10.)
            train,held=split(catalog,shape)
            if len(held)<50:
                raise Problem("INSUFFICIENT_STARS","可留出的可靠星点不足 50 个，请检查天空范围或更换参考序列。")
            all_stars=stars(rgb[:,:,1],sky=sky,flat=flat,snr=6.)
            weak=all_stars[cKDTree(catalog[:,:2]).query(all_stars[:,:2])[0]>1]
            _,weak_hold=split(weak,shape)
            records.append(dict(frame_id=key,reference=True,stars=len(catalog),held=len(held),
                                faint_candidates=len(weak),faint_held=len(weak_hold)))
            frame=rgb
            valid=np.ones(shape,bool)
        else:
            cat=stars(rgb[:,:,1],sky=sky,flat=flat,snr=5.)
            matrix,gain,err,poly=fit(train,cat,shape)
            frame,valid=remap(rgb,matrix,poly)
            stats=measure(held,frame,valid,err,sky,flat)
            record=dict(frame_id=key,alignment=stats,ref_to_src=matrix.tolist(),residual=poly.tolist(),gain=gain)
            if len(weak_hold)>=50:
                try:
                    record["faint"]=measure(weak_hold,frame,valid,err,sky,flat)
                except Problem as exc:
                    record["faint"]=dict(unavailable=exc.code)
            records.append(record)
            import json
            with (out/"residuals.jsonl").open("a",encoding="utf8") as stream:
                print(json.dumps(record),file=stream)
            frame*=gain
        del rgb
        if i<seed_count:
            frames.append(frame)
            masks.append(valid)
            if i+1==seed_count:
                acc=Accumulator(frames,masks,progress)
                for n,(a,m) in enumerate(zip(frames,masks)):
                    progress("pilot",n,seed_count)
                    acc.add(a,m)
                del a,m,frames,masks
        else:
            acc.add(frame,valid)
        del frame,valid
    progress("registration",len(ids),len(ids))
    master,neff,weights=acc.finish()
    info.update(pilot_ids=schedule[:seed_count],reference_snr=10,measurement_snr=5)
    return reference,daylight,master,neff,weights,records,info