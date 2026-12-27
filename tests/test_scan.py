import asyncio
import hashlib
import json
from pathlib import Path
from tempfile import mkdtemp
import unittest
from unittest.mock import patch
import numpy as np

from shixing.application.project import Project, Problem, save
from shixing.application.service import Service
from shixing.adapters.mcp_stdio import dispatch
from shixing.engine.scan import analyze, orient, signed, transition
from shixing.contracts.local import SCHEMAS
from jsonschema import Draft202012Validator


def fixture(data):
    meta = dict(model="ILCE-6400", orientation="1", width=600, height=400,
                timestamp="2026:01:01 01:00:" + data.decode(), exposure=4., aperture=3.5, iso=500, focal=9.)
    image = np.random.default_rng(0).normal(0, .05, (160, 240)).astype("f")+1
    image[5::17, 7::12] += 4
    return meta, image


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(mkdtemp(prefix="拾星 中文 路径 ")).resolve()
        self.source = self.folder / "素材"
        self.source.mkdir()
        config = self.folder/"config.json"
        save(config, dict(source=str(self.source), work=str(self.folder/"work"), project_id="p", source_id="s"))
        self.project = Project(config)

    def test_storage_schemas(self):
        for name, schema in SCHEMAS.items():
            Draft202012Validator.check_schema(schema)
            self.assertEqual(schema, json.loads((Path(__file__).resolve().parents[1]/"docs"/(name+".schema.json")).read_text("utf8")))

    def test_signed_orientation(self):
        a = np.arange(6).reshape(2, 3)
        self.assertLess(signed(a, 3, 10).min(), 0)
        with self.assertRaises(ValueError):
            signed(a, 2, 2)
        self.assertEqual(orient(a, 5).tolist(), [[0,3],[1,4],[2,5]])
        self.assertEqual(orient(a, 7).tolist(), [[5,2],[4,1],[3,0]])
        for i in range(1,9):
            self.assertTrue(np.array_equal(a, orient(orient(a,i), {6:8,8:6}.get(i,i))))

    def test_empty_corrupt_and_duplicate(self):
        self.assertEqual(analyze([])[0]["groups"], [])
        for name in ["坏片.aRw", "副本.ARW"]:
            (self.source/name).write_bytes(b"invalid")
        m, plans, _ = analyze(self.project.inputs())
        self.assertEqual(m["duplicates"], 1)
        self.assertFalse(plans)
        self.assertTrue(m["frames"][0]["flags"])
        with patch("shixing.engine.scan.exifread.process_file", return_value={}):
            self.assertIsNone(analyze(self.project.inputs())[0]["frames"][0]["meta"])

    def test_tie_shuffle(self):
        for i in range(4):
            (self.source/f"{i}.arw").write_bytes(f"0{i}".encode())
        def same(data):
            meta,img = fixture(data)
            meta["timestamp"] = "2026:01:01 01:00:00"
            return meta,img
        inputs = self.project.inputs()
        m, plans, _ = analyze(inputs, decoder=same)
        self.assertFalse(plans)
        self.assertEqual(m, analyze(list(reversed(inputs)), decoder=same)[0])
        self.assertTrue(all(row["time_status"] == "tie" for row in m["frames"]))

    def test_escape(self):
        self.project.selection = ["../bad.arw"]
        with self.assertRaises(Problem):
            self.project.inputs()
        self.project.selection = None
        self.assertFalse(self.project.inputs())

    def test_request_lifecycle(self):
        async def test():
            service = Service(self.project)
            args = dict(project_id="p", request_id="a", source_id="s")
            async def call(a):
                return await dispatch(service, "scan_folder", a)
            queued = await call(args)
            self.assertEqual(queued, await call(args))
            self.assertEqual((await call(dict(args, recursive=True)))["error"]["code"], "REQUEST_CONFLICT")
            poll = dict(job_id=queued["job_id"], action="get", project_id="p")
            await dispatch(service, "job_control", dict(poll, request_id="stop", action="cancel"))
            await asyncio.gather(*service.tasks)
            self.assertEqual((await dispatch(service, "job_control", poll))["state"], "cancelled")
            queued = await call(dict(args, request_id="fresh"))
            await asyncio.gather(*service.tasks)
            other = Service(self.project)
            poll.update(job_id=queued["job_id"])
            reply = await dispatch(other, "job_control", poll)
            self.assertEqual(reply["state"], "succeeded")
            self.assertNotIn(str(self.source), str(reply))
            with other.transaction() as db:
                db.execute("INSERT INTO jobs(id,tool,state) VALUES('j_lost','scan_folder','running')")
            restarted = Service(self.project)
            poll.update(job_id="j_lost")
            self.assertEqual((await dispatch(restarted,"job_control",poll))["error"]["code"], "INTERRUPTED")
        asyncio.run(test())

    def test_stale_and_cross_group(self):
        for i in range(4):
            (self.source/f"{i}.arw").write_bytes(f"0{i}".encode())
        m,p,_ = analyze(self.project.inputs(), decoder=fixture)
        service = Service(self.project)
        with service.transaction() as db:
            db.execute("INSERT INTO scans VALUES('j',0,?)",(json.dumps(dict(manifest=m,plans=p)),))
        args = dict(plan_id=p[0]["plan_id"])
        with self.assertRaises(Problem) as e:
            service.resolve(dict(args, include_ids=["other"]), lambda *a: None)
        self.assertEqual(e.exception.code,"CROSS_GROUP")
        (self.source/"0.arw").write_bytes(b"changed")
        with self.assertRaises(Problem) as e:
            service.resolve(args, lambda *a: None)
        self.assertEqual(e.exception.code, "STALE_PLAN")