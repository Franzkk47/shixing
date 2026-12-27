import io
import unittest
from pathlib import Path
from tempfile import mkdtemp
import cv2
import numpy as np
from PIL import Image

from shixing.application.project import Problem
from shixing.application.masks import parse_png, read, identity
from shixing.engine.registration import stars
from shixing.engine.stream import order, Accumulator
from shixing.engine.sky import textured_horizon
from shixing.qc.landscape import coverage, seam
from shixing.qc.alignment import faint_check


def png(a):
    stream=io.BytesIO()
    Image.fromarray(a).save(stream,format="PNG")
    return stream.getvalue()


class MaskTests(unittest.TestCase):
    def setUp(self):
        self.a=np.zeros((160,240),"u1")
        self.a[:90]=255
        self.data=png(self.a)

    def test_validate_before_computing(self):
        self.assertTrue(np.array_equal(parse_png(self.data,self.a.shape),self.a))
        self.assertTrue(np.array_equal(parse_png(png(np.repeat(self.a[:,:,None],3,axis=2)),self.a.shape),self.a))
        for bad in (b"invalid",png(self.a.T),png(self.a//2),png(self.a*0),
                    png(np.dstack([self.a,self.a,self.a*0])),png(np.repeat(self.a[:,:,None],4,2))):
            with self.subTest(size=len(bad)),self.assertRaises(Problem):
                parse_png(bad,self.a.shape)

    def test_binding_and_feather(self):
        root=Path(mkdtemp(prefix="拾星 mask "))
        key=identity("p","r",self.data)
        path=root/(key+".png")
        path.write_bytes(self.data)
        w,evidence=read(root,key,"p","r",self.a.shape)
        self.assertEqual(evidence["mask_id"],key)
        self.assertTrue((w[90:]==0).all())
        self.assertTrue((w[:50]==1).all())
        self.assertTrue(((w>0)&(w<1)).any())
        for k,p,r in [(key,"p2","r"),(key,"p","r2"),("../bad","p","r")]:
            with self.assertRaises(Problem):
                read(root,k,p,r,self.a.shape)
        path.write_bytes(png(255-self.a))
        with self.assertRaisesRegex(Problem,"不符"):
            read(root,key,"p","r",self.a.shape)

    def test_lit_building_not_in_catalog(self):
        rng=np.random.default_rng(65)
        a=rng.normal(1,.005,(1024,1536)).astype("f")
        a[810:]=rng.uniform(.05,5,(214,1536))
        w,info=textured_horizon(a)
        self.assertEqual(info["method"],"bottom-texture-1")
        self.assertTrue((w[810:]==0).all())
        self.assertTrue((w[:600]==1).all())
        stars_only=np.zeros_like(a)
        stars_only[150:700:50,100:1400:50]=.8
        stars_only[833:1000:17,30:1500:17]=3.0
        frame=cv2.GaussianBlur(stars_only,(9,9),1.6)+rng.normal(0,.0001,a.shape).astype("f")
        catalog=stars(frame,sky=w==1)
        self.assertGreater(len(catalog),200)
        self.assertTrue((catalog[:,1]<810).all())
        with self.assertRaises(Problem):
            textured_horizon(np.full_like(a,.3))


class SequenceTests(unittest.TestCase):
    def test_missing_faint_observations(self):
        good=dict(alignment={},faint=dict(in_view=100,matched=98))
        missing=dict(alignment={},faint=dict(unavailable="INSUFFICIENT_STARS"))
        self.assertEqual(faint_check([missing])["status"],"unknown")
        self.assertEqual(faint_check([good])["status"],"pass")
        self.assertEqual(faint_check([good,missing])["status"],"warn")

    def test_pilot_order(self):
        for n in (3,4,5,6,23,100):
            ids=list(range(n))
            plan=order(ids,ids[n//2])
            self.assertEqual(plan[0],ids[n//2])
            self.assertEqual(sorted(plan),ids)

    def test_stream_constant_and_outlier(self):
        def frame():
            return np.full((245,100,3),-.002,"f")
        valid=np.ones((245,100),bool)
        a=Accumulator([frame() for _ in range(5)],[valid]*5,lambda *a:None)
        for i in range(23):
            image=frame()
            mask=valid.copy()
            if i:
                mask[0]=False
            if i==15:
                image[150,50]=8.
            a.add(image,mask)
        master,n,weight=a.finish()
        self.assertTrue(np.allclose(master,-.002))
        self.assertEqual(n[150,50],22)
        self.assertTrue((n[0]==1).all())
        self.assertEqual(n[-1,0],23)
        self.assertTrue(np.allclose(n,weight))

    def test_zero_weight_block(self):
        valid=np.ones((32,32),bool)
        image=np.ones((32,32,3),"f")
        acc=Accumulator([image],[valid],lambda *a:None)
        acc.add(image,~valid)
        with self.assertRaises(Problem):
            acc.finish()

    def test_coverage_excludes_ground_and_reports_gaps(self):
        sky=np.ones((80,120),bool)
        sky[-20:]=False
        support=sky.astype("f")*5
        support[:10,:10]=3
        result,table=coverage(support,support,sky)
        self.assertAlmostEqual(result["value"],.6)
        self.assertEqual(result["status"],"warn")
        self.assertEqual(result["sample_count"],2)
        self.assertEqual(table["unsupported_pixels"],0)
        support[0,0]=0
        self.assertEqual(coverage(support,support,sky)[0]["status"],"fail")
        sky[:10]=False
        self.assertEqual(coverage(support,support,sky)[0]["status"],"unknown")

    def test_edge_shift_and_second_outline(self):
        weight=np.zeros((512,1200),"f")
        weight[:260]=1
        flat=np.zeros_like(weight)
        self.assertEqual(seam(flat,flat,weight)[0]["status"],"unknown")
        a=np.zeros_like(weight)
        for x in range(0,1200,33):
            a[222+x%27:305,x:x+15]=.75
        self.assertEqual(seam(a,a,weight)[0]["status"],"pass")
        shifted=np.roll(a,5,axis=1)
        check,details=seam(a,shifted,weight)
        self.assertEqual(check["status"],"warn")
        self.assertAlmostEqual(check["value"],5,delta=.15)
        ghost=a*.65+np.roll(a,8,axis=0)*.35
        check,details=seam(a,ghost,weight)
        self.assertEqual(check["status"],"warn")
        self.assertGreater(details["worst"]["extra_edge_ratio"],.08)