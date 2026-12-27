"""Bounded-memory sky stack. At most five pilot images plus one incoming frame."""
import numpy as np
from shixing.application.project import Problem


def order(ids,reference):
    others=[x for x in ids if x!=reference]
    pilot=[others[i] for i in np.linspace(0,len(others)-1,min(len(others),4),dtype=int)]
    return [reference]+pilot+[i for i in others if i not in pilot]


class Accumulator:
    def __init__(self,frames,masks,progress):
        h,w=frames[0].shape[:2]
        self.med=np.empty((h,w),"f")
        self.tol=np.empty_like(self.med)
        self.total=np.zeros_like(frames[0])
        self.sum_w=np.zeros_like(self.med)
        self.sum_w2=np.zeros_like(self.med)
        for y in range(0,h,96):
            progress("noise",y,h)
            sl=slice(y,y+96)
            g=np.stack([np.where(m[sl],f[sl,:,1],np.nan) for f,m in zip(frames,masks)])
            med=np.nanmedian(g,axis=0)
            self.med[sl]=med
            self.tol[sl]=np.nanmedian(np.abs(g-med),axis=0)
        floor=max(float(np.median(self.tol[::4,::4])),1.e-10)
        np.maximum(self.tol,floor,out=self.tol)
        self.tol*=5

    def add(self,frame,valid):
        for y in range(0,len(frame),128):
            sl=slice(y,y+128)
            err=np.abs(frame[sl,:,1]-self.med[sl])
            wt=np.where(valid[sl],np.clip(2-err/self.tol[sl],0,1),0)
            self.total[sl]+=frame[sl]*wt[:,:,None]
            self.sum_w[sl]+=wt
            self.sum_w2[sl]+=wt*wt

    def finish(self):
        if not (self.sum_w>0).all():
            raise Problem("NO_COVERAGE","存在无支持区域，无法生成完整母版。")
        self.total/=self.sum_w[:,:,None]
        neff=self.sum_w**2/self.sum_w2
        return self.total,neff,self.sum_w