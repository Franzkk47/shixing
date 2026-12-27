"""Frozen synthetic tripods. No camera photographs or optional desktop clients."""
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch
import asyncio
import json
import unittest
import cv2
import numpy as np
from shixing.application.service import Service
from shixing.application.project import Project, save
from shixing.application.masks import register
from shixing.adapters.cli import wait
from shixing.engine.scan import analyze


class PipelineTest(unittest.TestCase):
    def test_masked_long_burst_to_revision(self):
        root=Path(mkdtemp(prefix="拾星 集成 ")).resolve()
        source=root/"in"
        source.mkdir()
        cfg=root/"local.json"
        save(cfg,dict(project_id="p",source_id="s",source=str(source),work=str(root/"work")))
        for i in range(11):
            (source/f"frame {i:02}.arw").write_bytes(f"{i:02}".encode())
        project=Project(cfg)
        service=Service(project)
        rng=np.random.default_rng(2287)
        g=np.zeros((720,1080),"f")
        y,x=np.mgrid[35:520:24,35:1050:24]
        g[y+rng.integers(-6,7,y.shape),x+rng.integers(-6,7,x.shape)]=rng.uniform(.15,.95,x.shape)
        g=cv2.GaussianBlur(g,(9,9),1.2)+.02
        g[570:]=.007
        def inspect(data):
            return dict(model="ILCE-6400",orientation="1",width=1080,height=720,
                timestamp="2026:12:01 00:00:"+data.decode(),exposure=4.,aperture=2.8,iso=500,focal=9.),g
        manifest,plans,_=analyze(project.inputs(),decoder=inspect)
        plan=plans[0]["plan_id"]
        with service.transaction() as db:
            db.execute("INSERT INTO scans VALUES('j',0,?)",(json.dumps(dict(manifest=manifest,plans=plans)),))
        def decode(path,fid,meta):
            shifted=np.roll(g,int(path.read_bytes())-5,axis=1)
            return np.repeat(shifted[:,:,None],3,axis=2),np.ones(3,"f")
        mask=np.zeros_like(g,dtype="u1")
        mask[:550]=255
        file=root/"天空.png"
        file.write_bytes(cv2.imencode(".png",mask)[1].tobytes())
        key=register(service,plan,file)["mask_id"]
        def call(name,req,**params):
            return asyncio.run(wait(service,name,dict(project_id="p",request_id=req,**params)))
        with patch("shixing.engine.stack.decode",decode),patch("shixing.application.looks.decode",decode):
            stack=call("build_stack","stack",mask_id=key,plan_id=plan)
            self.assertEqual(stack["state"],"succeeded",stack)
            value=stack["result"]
            self.assertEqual(len(value["used_ids"]),11)
            self.assertNotEqual(value["effective_plan_id"],plan)
            self.assertEqual(value["qc"]["checks"][0]["status"],"pass")
            rev=call("render_look","look",stack_id=value["stack_id"])
            self.assertEqual(rev["state"],"succeeded",rev)
            payload=json.loads((project.work/rev["result"]["recipe_ref"]).read_text("utf8"))
            self.assertEqual(payload["horizon"]["mask_id"],key)
            self.assertEqual(payload["effective_plan_id"],value["effective_plan_id"])
            self.assertTrue((project.work/rev["result"]["review_ref"]).is_file())
            sid=rev["result"]["revision_id"]
            bad=call("export_master","no",revision_id=sid,formats=["tiff16"])
            self.assertEqual(bad["error"]["code"],"QC_BLOCKED")
            other=call("build_stack","stale",mask_id=key,plan_id=plan,exclude_ids=[value["reference_id"]])
            self.assertEqual(other["error"]["code"],"STALE_MASK")