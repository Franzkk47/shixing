"""Natural field, adapted from V3 separate/tone/natural_field and V2 denoise_grade.
Inputs are signed sensor fractions, in oriented, optically corrected coordinates.
"""
import cv2
import numpy as np
from .background import remove_background_gradient
from shixing.application.project import Problem


def luma(x):
    return cv2.transform(x,np.array([[.2126,.7152,.0722]],'f'))



def smooth(x):
    z=np.clip(x,0.,1.)
    return z*z*(3-2*z)
def resize(x,hw,mode=cv2.INTER_LINEAR):
    return cv2.resize(x,(hw[1],hw[0]),interpolation=mode)
def blur(x,sigma):
    if sigma<=3:return cv2.GaussianBlur(x,(0,0),sigma)
    step=max(1,int(sigma/1.8))
    a=cv2.resize(x,None,fx=1/step,fy=1/step,interpolation=cv2.INTER_AREA)
    return resize(cv2.GaussianBlur(a,(0,0),sigma/step),x.shape,cv2.INTER_CUBIC)
def field(rgb,noise):
    """Diffuse sky and stars with saturation-aware exclusion radii at half resolution."""
    l=luma(rgb)
    floor=cv2.medianBlur(cv2.medianBlur(l,5),5)
    # Remove high excursions before the first smoothing. A plain low pass
    # would redistribute flux from the brightest cores across tens of pixels.
    coarse=resize(np.minimum(l,floor+noise), (len(l)//3,l.shape[1]//3),cv2.INTER_AREA)
    coarse=cv2.medianBlur(coarse,5)
    pedestal=resize(blur(coarse,1.6),l.shape,cv2.INTER_CUBIC)
    soft=blur(l,.66)
    excess=(soft-pedestal)/noise
    # Exclude extended wings around bright local maxima. Suppression is confined
    # to the diffuse estimate. Unmasked star data are retained separately.
    peak=(cv2.dilate(soft,np.ones((9,9),np.uint8))==soft)
    trust=np.ones_like(l)
    for level,radius in [(13,3),(45,4),(150,6),(500,9),(1400,13)]:
        seed=(peak & (excess>level)).astype('uint8')
        element=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*radius+1,2*radius+1))
        trust[cv2.dilate(seed,element)>0]=0
    trust*=1-smooth((excess-2.05)/2.5)
    # Mask-normalized convolution. Progressively fill only poorly supported
    # samples from wider annuli. Never use an unmasked bright core as fallback.
    safe=np.minimum(l,pedestal+3*noise)
    fine=rgb-((l-safe)[...,None])
    fine=np.clip(fine,pedestal[...,None]*.25-noise[...,None]*6,
                 pedestal[...,None]*2.4+noise[...,None]*6)
    q=(l.shape[0]//2,l.shape[1]//2)
    weights=resize(trust,q,cv2.INTER_AREA)
    num=resize(fine*trust[...,None],q,cv2.INTER_AREA)
    model=np.zeros_like(num)
    for scale in (14.,6.,2.6,1.05):
        den=blur(weights,scale)
        val=blur(num,scale)/np.maximum(.001,den[...,None])
        if scale==14.:
            model=val
        else:
            model+=smooth((den-.08)/.48)[...,None]*(val-model)
    return model,trust



def srgb(x):
    x=np.clip(x,0,1)
    return np.where(x<=.0031308,12.92*x,1.055*x**(1/2.4)-.055)


def prepare_diffuse(c,mask,sigma):
    # Fit in linear sRGB. Retain measured sky chromaticity at reduced strength.
    # Airglow and residual lens transmission interact multiplicatively.
    # Refit the smooth radial residual over valid sky, including vignetted corners.
    _,logmodel=remove_background_gradient(np.log(np.maximum(c,.055)),mask)
    model=np.exp(np.clip(logmodel,-3.,3.))
    valid=mask>.99
    baseline=np.median(c[valid],axis=0)
    residual=(c-model)/np.maximum(.55,luma(model)[...,None])**.75
    h,w=valid.shape
    y,x=np.ogrid[:h,:w]
    radius=np.hypot((y+.5-h/2),(x+.5-w/2))/(np.hypot(h,w)/2)
    bins=np.linspace(0,1,90)
    band=np.minimum(89,np.int32(radius*90))
    order=np.argsort(band[valid])
    z=residual[valid][order]
    count=np.bincount(band[valid],minlength=90)
    v=np.zeros((90,3),'f')
    offset=0
    for i,n in enumerate(count):
        if n>=30:
            segment=z[offset:offset+n]
            v[i]=np.percentile(segment,32,axis=0)
        offset+=n
    v=cv2.GaussianBlur(v[:,None,:],(1,7),1.2)[:,0]
    # Subtract only narrow radial variation in the core, stronger near sensor edge.
    broad=cv2.GaussianBlur(v[:,None,:],(1,39),6)[:,0]
    v=v-broad+smooth((bins-.63)/.27)[:,None]*broad
    for j in range(3):
        residual[...,j]-=np.interp(radius,(np.arange(90)+.5)/90,v[:,j])
    residual*=1-.44*smooth((radius-.72)/.24)[...,None]
    # Per-radius high frequency correction from V3 ring_fit, with robust support.
    from scipy.ndimage import gaussian_filter1d
    idx=np.rint(radius*(np.hypot(h,w)/2)).astype(int)
    low=blur(residual,15)
    high=blur(residual,1.25)-low
    for j in range(3):
        v=high[...,j]
        noise=max(float(np.median(abs(v[valid]))*2.2),.002)
        wt=valid/(1+(v/(3*noise))**2)
        den=gaussian_filter1d(np.bincount(idx.ravel(),wt.ravel()),1.)
        num=gaussian_filter1d(np.bincount(idx.ravel(),(v*wt).ravel()),1.)
        q=num/np.maximum(den,35)
        residual[...,j]-=(q-gaussian_filter1d(q,15))[idx]
    d=luma(residual)
    lo,hi=np.percentile(blur(d,4)[valid],[25,99.5])
    sky_range=float(np.percentile(luma(model)[valid],95)/max(.1,np.percentile(luma(model)[valid],5)))
    pollution=float(smooth((sky_range-2.1)/2.1))
    # Do not map a noise-dominated diffuse span onto the full tonal range.
    initial=max((hi-lo)/4.8,.015,.105*pollution)
    scale=max(initial,sigma*.75)
    d=(d-lo)/scale
    n,sm,a,b,big=[blur(d,r) for r in (1.35,3.8,9,26,67)]
    contrast=smooth((b+.24)/2.)
    detail=(d-n)*(.13+.39*contrast)+(n-sm)*(.26+.43*contrast)+(sm-a)*(.55+.5*contrast)
    if initial<scale:
        detail*=initial/scale
    tone=detail+(a-b)*1.18+(b-big)*1.015+big
    tone+=.25*smooth((big+.08)/1.35)*smooth((.65-tone)/1.6)
    # V3 curve calibrated in display code values. Use as an exposure target,
    # apply chromaticity and local temperature in linear light before sRGB OETF.
    L=4.5+98*np.arcsinh(np.logaddexp(0,(tone+.34+.32*smooth((big+.24)/1.8))*2.64)/6.95)
    L=268*np.tanh(L/268)/255
    L+=.035*pollution
    cl=.58*blur(residual,5.8)+.42*blur(residual,14)
    temp=(cl[...,0]-cl[...,2])/(scale*4+np.maximum(luma(cl),0))
    mag=(.5*(cl[...,0]+cl[...,2])-cl[...,1])/(scale*5+np.maximum(luma(cl),0))
    temp=.65*temp+.35*blur(temp,17)
    mag=blur(mag,9)
    chrom=np.stack([temp+.38*mag,-.36*mag,-temp+.4*mag],axis=-1)
    chrom=np.tanh(chrom*1.12)*(.18+.6*smooth((b+.3)/2.3))[...,None]
    chrom+=.14*np.tanh(baseline/max(float(baseline.mean()),.01)-1.)
    return L,chrom,dict(scale=float(scale),floor=float(lo),baseline=baseline.tolist(),sky_range=sky_range,noise_limited=bool(initial<scale))

def prepare(sky,ref,weight,cal):
    """Fixed layers. Keep all source-scale statistics and masks unchanged."""
    h,w=weight.shape
    full=(h,w)
    valid=weight==1
    if not valid.any() or not np.isfinite(sky).all() or not np.isfinite(ref).all():
        raise Problem("QC_BLOCKED","母版非有限或无有效天空。")
    matrix=np.asarray(cal['matrix'],'f')
    # Meter on supported sky only. Avoid amplification of matrix noise in the star fit.
    mid=float(np.median(sky[::5,::5,1][valid[::5,::5]]))
    if not mid>0:
        raise Problem("QC_BLOCKED","有效天空信号不足。")
    half=resize(sky,(h//2,w//2),cv2.INTER_AREA)/mid
    half=cv2.transform(half,matrix)
    y=cv2.transform(sky,(np.array([[.2126,.7152,.0722]],'f')@matrix)/mid)
    # Estimate noise from local high-frequency MAD after resampling.
    u=luma(half)
    hp=u-blur(u,1.35)
    tiles=np.array([[np.median(abs(x-np.median(x))) for x in np.array_split(row,24,1)]
                    for row in np.array_split(hp,16)],'f')*1.4826
    sigma=max(float(np.median(tiles)),1.e-5)
    noise=resize(np.clip(cv2.medianBlur(tiles,3),.55*sigma,4*sigma),u.shape)
    c,trust=field(half,noise)
    L0,chroma,stats=prepare_diffuse(c,resize(weight,c.shape,cv2.INTER_AREA),sigma)
    stats.update(noise=sigma,meter=mid)
    pedestal=resize(luma(c),full,cv2.INTER_CUBIC)
    n=resize(noise,full)
    detail=blur(y,.98)-pedestal
    confidence=smooth((detail/n-2.25)/2.35)
    confidence=blur(cv2.dilate(confidence,np.ones((3,3),np.uint8)),.86)
    flux=np.maximum(0,.51*y+.49*blur(y,.76)-pedestal-.88*n)*confidence
    texture=.014*np.tanh((blur(y,.78)-pedestal)/n)*(1-confidence)
    del confidence,detail,pedestal,n,y
    rgb=blur(np.maximum(half-resize(c,half.shape),0),2.25)
    lum=luma(rgb)
    t=np.tanh((rgb[...,0]-rgb[...,2])/(lum+3*sigma))
    m=np.tanh((.5*(rgb[...,0]+rgb[...,2])-rgb[...,1])/(lum+4*sigma))
    co=blur(np.stack([t*.92+m*.16,-m*.21,-t+m*.22],axis=-1),1.35)
    gain=max(float(np.percentile(flux[::3,::3][valid[::3,::3]],99.87))*.46,6*sigma)
    stats["stellar_scale"]=gain
    peak=cv2.dilate(flux,np.ones((5,5),'u1'))
    v=flux/gain*(1-.35*smooth(peak/(gain*2))*(1-flux/(peak+1e-6)))

    del peak,half,rgb,trust
    f=target=None
    if valid.all():
        land=np.zeros_like(sky)
    else:
        # Reference only. Smooth shadows at multiple scales, preserve strong edges.
        g=cv2.transform(ref,(np.array([[.2126,.7152,.0722]],'f')@matrix)/mid)
        g=2*np.arcsinh(g/2)
        a,b,c=[blur(g,r) for r in (1.12,3.1,10)]
        adj=smooth(abs(b-c)/(.15+sigma))
        u=c+(b-c)*(.79+.21*adj)+(a-b)*(.23+.73*adj)+(g-a)*(.06+.20*adj)
        L=.023+.64*np.tanh(.15*np.logaddexp(0,(u-.19)*1.38))
        tint=cv2.transform(blur(ref,11),matrix)/mid
        tint=tint/np.maximum(tint.mean(axis=2,keepdims=True),.18)-1
        # Reduce the stationary sky pedestal and preserve local edge contrast.
        land=L[...,None]*(1+.12*np.tanh(tint))
        land*=.72
        # Hold the airglow around silhouettes below the brightness of point lights.
        density=float(smooth((stats["sky_range"]-2.1)/2.1))
        land/=1+density*.53
        # Reference sky above a detected ridge can be much noisier than the stack.
        # Shrink low-contrast variations while protecting posts and windows.
        small=blur(land,3)
        trend=blur(land,11)
        strength=smooth(abs(luma(small)-luma(trend))/.032)
        land=trend+(small-trend)*(.36+.64*strength[...,None])+(land-small)*(.23+.77*strength[...,None])
        # Gradually approach the reference exposure at irregular mask boundaries.
        # Sample the unadjusted base so the protected reference stays immutable.
        q=resize(weight,L0.shape,cv2.INTER_AREA)
        dist=cv2.distanceTransform(np.uint8(q>.98),cv2.DIST_L2,5)
        width=max(min(q.shape)*.115,5)
        # Blend toward the single-frame tone, even across a hard imported mask.
        # The transition is confined to sky. No arbitrary horizontal line.
        f=resize(1-smooth(dist/width),full)
        target=blur(land,6)

    return dict(L=L0,chrom=chroma,v=v,co=co,texture=texture,land=land,
                f=f,target=target,flux=flux,stats=stats)


def finish(layers,controls):
    L=layers["L"].copy()
    chrom=layers["chrom"].copy()
    co,texture,land,f,target=(layers[k] for k in ("co","texture","land","f","target"))
    full=land.shape[:2]
    L*=1-.43*controls["sky_darkness"]*(1-L)
    chrom+=np.array([-.22,.015,.32],'f')*((1-smooth((L-.12)/.31))*.9+controls['sky_coolness']*1.7)[...,None]
    base=srgb((((L[...,None]+.055)/1.055)**2.4)*np.exp(chrom))

    v=layers["v"].copy()
    v*=2**(1.35*controls["star_prominence"])
    white=blur(.94*(1-(1+v)**-1.25)*(1+.21*(1-smooth(v/.75))),.62)
    light=np.empty_like(land)
    for j in range(3):
        bright=white*(1+.69*resize(co[...,j],full)*(1-white*.97))
        layer=resize(base[...,j],full,cv2.INTER_CUBIC)
        light[...,j]=layer+(1-layer)*bright+texture*(1-white)

    if f is not None:
        for j in range(3):
            low=target[...,j]+white*(1-target[...,j])*(1-f*f)
            light[...,j]+=(low-light[...,j])*f

    return light,land,(base[...,1],None,layers["flux"],dict(layers["stats"]))


def proxy(layers,weight):
    """Downsample after metering, star separation and sky/background modelling."""
    factor=min(1., 1800/max(weight.shape))
    hw=tuple(round(i*factor) for i in weight.shape)
    small=dict(layers)
    for key in ("land","v","texture","target","f","co"):
        a=layers[key]
        if a is not None and max(a.shape[:2])>max(hw):
            small[key]=resize(a,hw,cv2.INTER_AREA)
    return small,resize(weight,hw,cv2.INTER_AREA)


class LayerCache:
    """One process-local entry per project. No persisted or user-supplied arrays."""
    def __init__(self):
        self.key=self.data=self.checks=None
        self.hit=False

    @staticmethod
    def fingerprint(data):
        from zlib import crc32
        from shixing.contracts.local import canonical
        return tuple((k,a.shape,a.dtype.str,crc32(memoryview(a).cast("B")))
                     if isinstance(a,np.ndarray) else (k,canonical(a)) for k,a in data.items())

    def obtain(self,key,compute):
        self.hit=False
        if self.key==key and self.data is not None:
            try:
                self.hit=self.fingerprint(self.data)==self.checks
            except (TypeError,ValueError,AttributeError,BufferError):
                pass
            if self.hit:
                return self.data
        self.key=self.data=self.checks=None
        layers=compute()
        for a in layers.values():
            if isinstance(a,np.ndarray):
                a.setflags(write=False)
        if sum(a.nbytes for a in layers.values() if isinstance(a,np.ndarray))<=1600*1024**2:
            self.checks=self.fingerprint(layers)
            self.data,self.key=layers,key
        return layers


def develop(sky,ref,weight,cal,scale,controls,*,cache=None,key=None,preview=None):
    def compute():
        return prepare(sky,ref,weight,cal)
    layers=compute() if cache is None or key is None else cache.obtain(key,compute)
    if preview:
        from .field import compose
        small,w=proxy(layers,weight)
        light,land,_=finish(small,controls)
        preview(compose(light,land,w))
        del small,w,light,land
    return finish(layers,controls)
