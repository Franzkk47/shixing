"""Cold and warm patch against an isolated copy of one existing project. No raw decoding."""
import asyncio
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from shixing.application.project import Project, save
from shixing.application.service import Service
from shixing.adapters.cli import wait


def prepare(config, dest):
    dest.mkdir(parents=True,exist_ok=False)
    settings=json.loads(config.read_text("utf-8-sig"))
    old=Path(settings["work"])
    settings["work"]=str(dest/"work")
    save(dest/"project.json",settings)
    project=Project(dest/"project.json")
    src=sqlite3.connect(old.as_uri()+"/jobs.sqlite3?mode=ro",uri=True)
    dst=sqlite3.connect(project.db)
    src.backup(dst)
    (head,)=dst.execute("SELECT rev FROM heads").fetchall()[0]
    selected=json.loads(dst.execute("SELECT payload FROM revisions WHERE rev=?",(head,)).fetchone()[0])
    builds=dst.execute("SELECT id,answer FROM jobs WHERE tool='build_stack' AND state='succeeded'").fetchall()
    job=next(j for j,answer in builds if json.loads(answer)["result"]["stack_id"]==selected["stack"])
    src.close()
    dst.close()
    shutil.copytree(old/job,project.work/job)
    shutil.copytree(old/selected["job"],project.work/selected["job"])
    return project,selected,job


async def test(project,base,job):
    service=Service(project)
    log=[]
    sid=project.ids["project_id"]
    images=[]
    for kind in ["cold","warm"]:
        args=dict(project_id=sid,request_id=uuid4().hex,base_revision_id=base["rev"],
                  action="patch",delta={"sky_coolness":-.1,"star_prominence":-.1})
        t=time.perf_counter()
        result=await service.execute("adjust_look",args)
        preview=None
        while result["state"] in ("queued","running"):
            await asyncio.sleep(.06)
            result=await service.execute("job_control",dict(project_id=sid,job_id=result["job_id"],action="get"))
            if result["stage"] in ("preview","review") and preview is None:
                preview=time.perf_counter()-t
        elapsed=time.perf_counter()-t
        assert result["state"]=="succeeded" and preview is not None,result
        assert service.layers.hit==(kind=="warm")
        folder=project.work/result["job_id"]
        images.append(np.load(folder/"display.npy",mmap_mode="r"))
        row=dict(run=kind,hit=service.layers.hit,preview_seconds=round(preview,3),total_seconds=round(elapsed,3),
                 job=folder.name,bytes=(folder/"display.npy").stat().st_size)
        print(row,flush=True)
        log.append(row)
        if kind=="cold":
            undo=await wait(service,"adjust_look",dict(project_id=sid,request_id=uuid4().hex,
                base_revision_id=result["result"]["revision_id"],action="undo"))
            assert undo["result"]["revision_id"]==base["rev"]
    assert np.array_equal(*images)
    protected=cv2.imdecode(np.fromfile(project.work/job/"support.png",np.uint8),cv2.IMREAD_UNCHANGED)==0
    orig=np.load(project.work/base["job"]/"display.npy",mmap_mode="r")
    equal=np.array_equal(orig[protected],images[1][protected])
    report=dict(runs=log,protected_pixels=int(protected.sum()),ground_equal=equal,cold_warm_equal=True)
    save(project.work.parent/"timing.json",report)
    print(report)
    assert equal


if __name__=="__main__":
    asyncio.run(test(*prepare(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())))
