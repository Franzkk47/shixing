"""Measured support and edge comparisons. A textureless band is inconclusive."""
import cv2
import numpy as np


def coverage(neff, weights, sky):
    if neff.shape!=sky.shape or weights.shape!=sky.shape:
        raise ValueError("coverage geometry")
    rows=[]
    h,w=sky.shape
    for r in range(8):
        for c in range(12):
            sl=np.s_[r*h//8:(r+1)*h//8,c*w//12:(c+1)*w//12]
            use=sky[sl]
            if use.mean()<.5:
                continue
            rows.append(dict(row=r,column=c,n=int(use.sum()),
                             n_eff=float(neff[sl][use].mean()),sum_w=float(weights[sl][use].mean())))
    middle=[d for d in rows if d["row"] in (3,4) and d["column"] in (5,6)]
    corners=[d for d in rows if d["row"] in (0,7) and d["column"] in (0,11)]
    missing=int(((neff<=0)&sky).sum())
    evidence=dict(grid=rows,unsupported_pixels=missing,sky_pixels=int(sky.sum()))
    check=dict(name="coverage_uniformity",status="unknown",value=None,sample_count=len(corners),
               unit="ratio",reason="缺少可比较的天空角落或中心区域。",suggested_fix="复核天空蒙版。")
    if middle and corners and min(x["sum_w"] for x in middle)>0:
        ratios={k:float(min(d[k] for d in corners)/np.mean([d[k] for d in middle])) for k in ("n_eff","sum_w")}
        evidence.update(ratios)
        check.update(value=ratios["n_eff"],status="warn" if min(ratios.values())<.85 else "pass",
                     reason=f"有效天空最弱角与中心的平均有效帧数比为 {ratios['n_eff']:.3f}，权重和比为 {ratios['sum_w']:.3f}。地面角不参与。",
                     suggested_fix="检查覆盖图边角。" if min(ratios.values())<.85 else "")
    if missing:
        check.update(status="fail",reason=f"天空有 {missing} 个像素无支持。",suggested_fix="请调整构图范围或选片。")
    return check,evidence


def _edges(patch):
    a=cv2.GaussianBlur(np.clip(patch,0,1),(7,7),1.3)
    dx=cv2.Sobel(a,cv2.CV_32F,1,0,ksize=3)
    dy=cv2.Sobel(a,cv2.CV_32F,0,1,ksize=3)
    return cv2.magnitude(dx,dy)


def _offset(curve,j):
    if j<=0 or j+1>=len(curve):
        return 0.
    a,b,c=map(float,curve[j-1:j+2])
    den=a-2*b+c
    return .5*(a-c)/den if den < -1e-6 else 0.


def seam(reference,current,weight):
    # Inspect both the blend and adjoining high-contrast silhouettes. A reference-only
    # landmark may be perfectly still while a second edge appears a few pixels away.
    h,w=weight.shape
    if reference.shape!=current.shape or reference.shape!=weight.shape:
        raise ValueError("seam geometry")
    edge=cv2.morphologyEx((weight>=.5).astype("u1"),cv2.MORPH_GRADIENT,np.ones((3,3),"u1"))
    rows=[]
    half=min(160,min(h,w)//6)
    border=12
    stride=max(48,half)
    for x in range(half+border,w-half-border,stride):
        ys=np.flatnonzero(edge[:,x])
        if not len(ys):
            continue
        y=int(np.clip(ys[0],half+border,h-half-border))
        window=np.s_[y-half-border:y+half+border,x-half-border:x+half+border]
        src=_edges(reference[window])
        dst=_edges(current[window])
        inner=np.s_[border:-border,border:-border]
        target=src[inner]
        cutoff=max(.10,float(np.median(target))*5)
        strong=target>cutoff
        if strong.sum()<max(80,half*1.5) or target.std()<.012:
            continue
        sim=cv2.matchTemplate(dst,target,cv2.TM_CCOEFF_NORMED)
        v,u=np.unravel_index(sim.argmax(),sim.shape)
        shift=float(np.hypot(u+_offset(sim[v],u)-border,v+_offset(sim[:,u],v)-border))
        # Count strong edges at 3–12 px from a corresponding reference edge.
        distance=cv2.distanceTransform((~strong).astype("u1"),cv2.DIST_L2,5)
        extra=(distance>=3)&(distance<=12)&(dst[inner]>cutoff)
        ratio=float(extra.sum()/strong.sum())
        rows.append(dict(x=x,y=y,shift=shift,correlation=float(sim[v,u]),
                         extra_edge_ratio=ratio,edge_pixels=int(strong.sum())))
    check=dict(name="ground_seam",unit="px",sample_count=len(rows),value=None,status="unknown",
               reason="边界带缺少可比较的稳定纹理。",suggested_fix="查看地平线原尺寸裁切。")
    if not rows:
        return check,dict(windows=rows,worst=None)
    worst=max(rows,key=lambda r:max(r["shift"],10*r["extra_edge_ratio"],2*(1-r["correlation"])))
    if len(rows)>=3:
        p90=float(np.percentile([r["shift"] for r in rows],90))
        extra=max(r["extra_edge_ratio"] for r in rows)
        low=min(r["correlation"] for r in rows)
        risk=p90>.75 or extra>.08 or low<.75 or max(r["shift"] for r in rows)>1.5
        check.update(value=p90,status="warn" if risk else "pass",
                     reason=f"接缝邻域边缘位移 P90 为 {p90:.3f} px，最弱相关 {low:.3f}，最大新增边缘比 {extra:.1%}。",
                     suggested_fix="复查最差区域是否有重影。" if risk else "请同时目视检查细小树梢与灯光。")
    return check,dict(windows=rows,worst=worst)