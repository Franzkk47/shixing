"""Sky support for star detection, independent of star fitting."""
import cv2
import numpy as np
from scipy.ndimage import median_filter, minimum_filter1d, gaussian_filter1d
from shixing.application.project import Problem
from .field import horizon


def textured_horizon(green):
    """Look for sustained, high-contrast texture connected to the bottom edge."""
    h,w = green.shape
    a = cv2.resize(green, (768,512), interpolation=cv2.INTER_AREA)
    smooth = cv2.GaussianBlur(a,(0,0),2)
    floor = max(float(np.median(a))*.35,1e-10)
    detail = np.abs(a-smooth)/np.maximum(smooth,floor)
    dense = cv2.blur((detail>.13).astype("f"), (13,13))>.20
    connected = cv2.morphologyEx(dense.astype("u1"),cv2.MORPH_CLOSE,np.ones((21,17),"u1"))
    _,labels = cv2.connectedComponents(connected)
    seeds = np.unique(labels[-10:])
    mask = np.isin(labels,seeds[seeds!=0])
    seen = mask.any(0)
    def refuse():
        raise Problem("MASK_REQUIRED","没有检测到可信的连续地景，请导入与参考帧同尺寸的黑白 PNG 蒙版。")
    if seen.mean()<.65:
        refuse()
    first = mask.argmax(0)
    x = np.arange(len(first))
    line = np.interp(x,x[seen],first[seen])
    center = float(np.median(line))
    if center<60 or center>500 or np.percentile(abs(line-center),90)>70:
        refuse()
    line = gaussian_filter1d(minimum_filter1d(median_filter(line,size=5),21),3)
    y = np.interp(np.linspace(0,767,w),x,line).astype("f")*h/512
    t = np.clip((y[None,:]-np.arange(h,dtype="f")[:,None]-h*.012)/(h*.030),0,1)
    return t*t*(3-2*t),dict(method="bottom-texture-1",edge_support=float(seen.mean()),
                              median_y=float(np.median(y)))


def estimate(green):
    try:
        return textured_horizon(green)
    except Problem:
        return horizon(green)