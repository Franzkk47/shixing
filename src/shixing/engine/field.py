"""Conservative dark-horizon candidate and field preview. Never assume a fixed horizon."""
import cv2
import numpy as np
from scipy.ndimage import median_filter, minimum_filter1d, gaussian_filter1d
from shixing.application.project import Problem


def horizon(green):
    h,w = green.shape
    a = cv2.resize(green, (384,256), interpolation=cv2.INTER_AREA)
    a = cv2.medianBlur(a,3)
    s = max(float(np.median(a)), 1e-10)
    a = np.clip(a/s, -.25, 3)
    # Require a coherent bright-to-dark edge and persistently darker region below it.
    profile = np.median(a,axis=1)
    contrast = profile[:-8]-profile[8:]
    center = int(np.argmax(contrast))+4
    def refuse():
        raise Problem("MASK_REQUIRED","未检测到连续可信的暗色地平线，请保留天空诊断并人工复核。")
    if (center<16 or center>244 or contrast.max()<.32
            or np.median(profile[center+4:])>.68*np.median(profile[center-16:center-4])):
        refuse()
    top, bottom = max(4,center-38), min(251,center+38)
    edges = a[top-4:bottom-4] - a[top+4:bottom+4]
    best = edges.argmax(0)+top
    good = (edges.max(0)>.30)&(abs(best-center)<27)
    if good.mean()<.68:
        refuse()
    x = np.arange(len(best))
    raw = np.interp(x,x[good],best[good])
    line = median_filter(raw, size=13)
    # Protect narrow posts and dark protrusions near the skyline on the reference.
    patch = a[:center+4]
    obstruction = (patch < .73*median_filter(patch,size=(1,29))) | (patch>2.35)
    obstruction = cv2.morphologyEx(obstruction.astype("u1"),cv2.MORPH_CLOSE,np.ones((5,3),"u1"))
    count,labels,stats,_ = cv2.connectedComponentsWithStats(obstruction.astype("u1"))
    for j in range(1,count):
        left,y,width,height,area = stats[j]
        if height>=4 and y+height>=line[left:left+width].min()-10 and y>center-70:
            line[left:left+width] = np.minimum(line[left:left+width],y)
    protect = gaussian_filter1d(minimum_filter1d(line,11),2)
    pos = np.interp(np.linspace(0,383,w),x,protect).astype("f")*h/256
    weight = np.clip((pos[None,:]-np.arange(h,dtype="f")[:,None]-h*.012)/(h*.035),0,1)
    return weight**2*(3-2*weight), dict(edge_support=float(good.mean()),median_y=float(np.median(pos)),
                                        method="dark-silhouette-1")


def separate(rgb, wb, scale):
    """Signed detail layers. A masked smooth estimate limits halos around point sources."""
    x = rgb*wb/scale
    lum = x @ np.array([.22,.70,.08],"f")
    coarse = cv2.GaussianBlur(lum,(0,0),2.4)
    resid = lum-coarse
    noise = max(float(np.median(np.abs(resid[::4,::4])))*1.4826,1e-5)
    core = (resid>4.5*noise).astype("u1")
    mask = cv2.dilate(core,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))).astype("f")
    keep = 1-mask
    weight = cv2.GaussianBlur(keep,(0,0),3.8)
    smooth = cv2.GaussianBlur(lum*keep,(0,0),3.8)/np.maximum(weight,.01)
    smooth[weight<.05]=coarse[weight<.05]
    star = np.maximum(0,lum-smooth-noise)*mask
    base = lum-star
    diffuse = cv2.GaussianBlur(base,(0,0),1.4)*.72 + base*.28
    chroma = x-lum[:,:,None]
    tint = cv2.GaussianBlur(chroma*keep[:,:,None],(0,0),3.8)/np.maximum(weight[:,:,None],.05)
    color = np.clip(chroma/np.maximum(lum[:,:,None],.15),-.6,.6)
    return diffuse,tint,star,color,noise


def paint(layers, controls):
    diffuse,tint,star,color,noise = layers
    # Preserve star centroid and hue by scaling the separate light contribution.
    low = cv2.GaussianBlur(diffuse,(0,0),7.0)
    detail = diffuse-low
    base = low + 1.24*detail
    t = np.logaddexp(0,(base-.27)*8)/8
    l = .42*np.arcsinh(.92*t)
    l *= 1-.36*controls["sky_darkness"]*np.exp(-1.7*t)
    bias = np.array([-.076,.011,.113],"f")*controls["sky_coolness"]
    sky = l[:,:,None]*(1+.57*np.tanh(tint/np.maximum(.40,low[:,:,None])) + bias)
    light = .36*np.arcsinh(star*1.32)*(1+.58*controls["star_prominence"])
    return sky+light[:,:,None]*(1+color*.6)


def compose(sky, reference, weight):
    blend = reference+(sky-reference)*weight[:,:,None]
    return np.clip(blend,0,1)


def ground(rgb, wb, scale):
    x = rgb*wb/scale
    y = x @ np.array([.22,.70,.08],"f")
    lum = cv2.GaussianBlur(y,(0,0),1.2)*.78 + .22*y
    tint = cv2.GaussianBlur(x-y[:,:,None],(0,0),3.5)
    l = .42*np.arcsinh(.92*np.logaddexp(0,(lum-.27)*8)/8)
    return l[:,:,None]*(1+.57*np.tanh(tint/np.maximum(.4,lum[:,:,None])))
