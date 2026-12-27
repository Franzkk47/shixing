import unittest
import numpy as np
import cv2
from shixing.application.project import Problem
from shixing.engine.field import horizon,compose,paint,separate
from shixing.engine.registration import remap,fit,split
from shixing.engine.stack import combine
from shixing.contracts.v01 import CONTROLS


class FieldTests(unittest.TestCase):
    def test_shift_outliers_and_holdout(self):
        rng=np.random.default_rng(912)
        src = np.column_stack([rng.uniform(20,2028,600),rng.uniform(20,1516,600),rng.uniform(.1,1,600)])
        ref = src.copy()
        ref[:,:2] += [4,-2]
        train,held = split(ref,(1536,2048))
        self.assertFalse(set(train[:,0]) & set(held[:,0]))
        self.assertTrue(.17<len(held)/len(ref)<.23)
        src[::6,:2] += [240,140]
        matrix,gain,err = fit(train,src)
        self.assertLess(err,.001)
        self.assertAlmostEqual(gain,1.,places=4)
        frame = np.zeros((100,200,3),"f")
        frame[38,28] = 1
        warped,valid = remap(frame,matrix)
        self.assertTrue(valid[36,32])
        self.assertTrue(np.allclose(warped[36,32],1))
        self.assertFalse(valid[0,0])
        identity,_ = remap(frame,np.eye(3))
        self.assertTrue(np.array_equal(frame,identity))

    def test_signed_and_coverage(self):
        frames = [np.full((40,36,3), -.001, "f") for _ in range(4)]
        frames[-1][4,4] = 1
        valid = [np.ones((40,36),bool) for _ in frames]
        valid[-1][0] = False
        avg, n = combine(frames, valid, lambda *a: None)
        self.assertTrue((avg<0).all())
        self.assertEqual(n[0,0],3)
        self.assertEqual(n[4,4],3)
        self.assertEqual(n[20,20],4)

    def test_dark_horizon_only(self):
        inpt = np.ones((256,384),"f")
        with self.assertRaises(Problem):
            horizon(inpt)
        inpt[160:] = .15
        m,_ = horizon(inpt)
        self.assertTrue((m[165:]==0).all())
        self.assertTrue((m[:100]==1).all())

    def test_control_isolation(self):
        rng=np.random.default_rng(0)
        raw=rng.normal(.7,.02,(256,384,3)).astype("f")
        raw[42:45,55:59] += 3
        layers=separate(raw,np.ones(3,"f"),1)
        before = [x.copy() for x in layers[:4]]
        controls=dict.fromkeys(CONTROLS,0.)
        base=paint(layers,controls)
        weight=np.ones(raw.shape[:2],"f")
        weight[150:]=0
        for field in CONTROLS:
            changed=paint(layers,{**controls,field:.1})
            self.assertGreater(np.max(abs(changed-base)),.001)
            self.assertTrue(np.array_equal(compose(changed,raw,weight)[150:],raw[150:]))
            for a,b in zip(before,layers):
                self.assertTrue(np.array_equal(a,b))
            if field=="star_prominence":
                self.assertTrue(np.array_equal(base[layers[2]==0],changed[layers[2]==0]))
                self.assertEqual(base[:,:,1].argmax(),changed[:,:,1].argmax())
            if field=="sky_darkness":
                self.assertLess(changed.mean(),base.mean())
            if field=="sky_coolness":
                self.assertGreater(changed[:,:,2].mean(),base[:,:,2].mean())
                self.assertLess(changed[:,:,0].mean(),base[:,:,0].mean())