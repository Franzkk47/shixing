"""Small synthetic tests for the shared selection, sidecar and fixed-layer cache."""
import asyncio
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
from unittest.mock import patch
import httpx
import numpy as np
import pytest
from shixing.application import state, boundary, masks, space
from shixing.application.service import Service
from shixing.application.project import Project, Problem, save
from shixing.adapters.lightbox import STATIC, make_app
from shixing.adapters.mcp_stdio import dispatch
from shixing.engine.natural import LayerCache, develop
from shixing.engine.field import compose
from shixing.engine.scan import analyze
from shixing.contracts.v01 import CONTROLS


@pytest.fixture
def service(tmp_path):
    root=tmp_path/"raw"
    root.mkdir()
    cfg=tmp_path/"草原.json"
    save(cfg,dict(project_id="p",source_id="s",source=str(root),work=str(tmp_path/"work")))
    return Service(Project(cfg))


def read(service):
    r=asyncio.run(dispatch(service,"get_project_state",{"project_id":"p"}))
    assert r["state"]=="succeeded",r
    return r["result"]


def scan(service):
    for n in range(6):
        (service.project.root/f"{n}.arw").write_bytes(f"{n:02}".encode())
    image=np.random.default_rng(0).normal(1,.05,(160,240)).astype("f")
    image[5::17,7::12]+=4
    def inspect(data):
        return dict(model="ILCE-6400",orientation="1",width=600,height=400,
                    timestamp="2026:01:01 01:00:"+data.decode(),exposure=4.,aperture=3.5,iso=500,focal=9.),image
    manifest,plans,paths=analyze(service.project.inputs(),decoder=inspect)
    job="j_"+"a"*32
    save(service.project.folder(job)/"local_paths.json",paths)
    with service.transaction() as db:
        db.execute("INSERT INTO scans VALUES(?,0,?)",(job,json.dumps(dict(manifest=manifest,plans=plans))))
        state.on_scan(db)
    return plans[0]


def test_space_budget(service):
    assert space.estimate([])["groups"]==0
    for i in range(4):
        (service.project.root/f"{i}.ARW").write_bytes(b"a"*1024)
    inputs=service.project.inputs()
    plan=space.estimate(inputs)
    assert plan["count"]==4 and plan["source"]==4096
    assert plan["minimum"]==5*space.GIB
    assert 1.3 < plan["added"]/space.GIB < 1.4
    assert "原片的" in space.describe(plan,6*space.GIB)
    assert "低于建议值" in space.describe(plan,4*space.GIB)
    groups=dict(manifest=dict(frames=[dict(frame_id=i,meta=dict(width=4024,height=6024)) for i in range(4)]),
                plans=[dict(reference_id=i) for i in range(4)])
    many=space.estimate(inputs,groups)
    assert many["groups"]==4 and many["minimum"]==7*space.GIB
    assert "低于建议值" in space.describe(many,6*space.GIB)
    service.project.selection=["missing.arw"]
    assert space.project_estimate(service.project) is None


def test_space_refresh_on_scan(service):
    async def probe():
        url="http://127.0.0.1:8888"
        app=make_app(service,"127.0.0.1:8888","secret")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=url) as client:
            await client.post("/session",headers={"Origin":url,"Authorization":"Bearer secret"})
            assert "0 张 RAW" in (await client.get("/state")).json()["disk"]["estimate"]
            scan(service)
            info=(await client.get("/state")).json()["disk"]
            assert "6 张 RAW" in info["estimate"] and "全部 1 组" in info["estimate"]
    asyncio.run(probe())


def test_readonly_during_writer_and_stale(service):
    with service.transaction() as db:
        db.execute("INSERT INTO jobs(id,tool,state) VALUES('test','build_stack','running')")
        assert read(service)["tasks"]==[]
    with service.readonly() as db:
        with pytest.raises(sqlite3.OperationalError):
            db.execute("UPDATE lightbox SET version=90")
        assert not db.execute("SELECT * FROM requests").fetchall()
    assert read(service)["tasks"][0]["job_id"]=="test"
    a=dict(project_id="p",request_id="abc",revision_id="r",formats=["jpg"],state_version=123)
    assert asyncio.run(dispatch(service,"export_master",a))["error"]["code"]=="STALE_STATE"
    assert read(service)["state_version"]==0


def test_view_preference_and_head_are_independent(service):
    with service.transaction() as db:
        for i in range(3):
            r=dict(rev=f"r{i}",parent=None,stack="s",controls=dict.fromkeys(CONTROLS,0))
            db.execute("INSERT INTO revisions VALUES(?,NULL,?)",(r["rev"],json.dumps(r)))
        db.execute("INSERT INTO heads VALUES('s','r2')")
    state.set_version(service,0,"viewing_revision_id","r0")
    state.set_version(service,1,"preferred_revision_id","r1")
    s=read(service)
    assert s["heads"]==[dict(stack_id="s",revision_id="r2")]
    assert s["viewing_revision_id"]=="r0" and s["preferred_revision_id"]=="r1"
    with pytest.raises(Problem,match="变化"):
        state.set_version(service,0,"viewing_revision_id","r2")
    with pytest.raises(Problem,match="变化"):
        state.set_version(service,1,"preferred_revision_id",None)
    with pytest.raises(Problem,match="已有版本"):
        state.set_version(service,2,"viewing_revision_id",None)
    state.set_version(service,2,"preferred_revision_id",None)
    assert read(service)==dict(s,preferred_revision_id=None,state_version=3)


def test_non_head_patch_rejected_before_queue(service):
    with service.transaction() as db:
        for rev,parent in [("old",None),("new","old")]:
            item=dict(stack="s",rev=rev,parent=parent,job=rev,controls=dict.fromkeys(CONTROLS,0),
                      qc=dict(status="pass",checks=[]))
            db.execute("INSERT INTO revisions VALUES(?,?,?)",(rev,parent,json.dumps(item)))
        db.execute("INSERT INTO heads VALUES('s','new')")
    args=dict(project_id="p",request_id="patch",base_revision_id="old",action="patch",
              delta=dict(sky_darkness=.1),state_version=0)
    reply=asyncio.run(dispatch(service,"adjust_look",args))
    assert reply["error"]["code"]=="REVISION_CONFLICT" and reply["job_id"] is None
    assert asyncio.run(dispatch(service,"adjust_look",args))==reply
    stale=dict(args,request_id="stale",state_version=1)
    assert asyncio.run(dispatch(service,"adjust_look",stale))["error"]["code"]=="STALE_STATE"
    with service.readonly() as db:
        assert not db.execute("SELECT 1 FROM jobs").fetchone()
    async def undo():
        request=dict(project_id="p",request_id="undo",base_revision_id="new",action="undo",state_version=0)
        queued=await dispatch(service,"adjust_look",request)
        assert queued["state"]=="queued"
        await asyncio.gather(*service.tasks)
    asyncio.run(undo())
    assert read(service)["heads"]==[dict(stack_id="s",revision_id="old")]
    assert asyncio.run(dispatch(service,"adjust_look",args))==reply


def test_manual_preflight_register_and_read(service):
    plan=scan(service)
    rgb=np.full((400,600,3),.08,"f")
    with patch("shixing.engine.stack.decode",return_value=(rgb,np.ones(3,"f"))):
        boundary.preflight(service,1,plan["plan_id"],[],[plan["reference_id"]])
    s=read(service)
    assert s["selection"]["reference_id"]!=plan["reference_id"]
    assert s["selection"]["boundary"]=="required"
    strokes=[dict(mode="line",points=[[560,310],[30,300]]),
             dict(mode="land",points=[[250,200],[250,310]],size=28),
             dict(mode="erase",points=[[250,210]],size=10)]
    boundary.confirm(service,2,"manual",strokes)
    sel=read(service)["selection"]
    w,_=masks.read(service.project.work,sel["mask_id"],plan["plan_id"],sel["reference_id"],(400,600))
    assert w[380,5]==0 and w[50,50]==1 and w[220,250]==0 and w[210,250]>0
    boundary.confirm(service,3,"manual",[dict(mode="land",points=[[80,90]],size=15)])
    new=read(service)["selection"]["mask_id"]
    binary=masks.parse_png((service.project.work/(new+".png")).read_bytes(),(400,600))
    assert binary[90,80]==0 and binary[380,5]==0 and binary[210,250]==255
    with pytest.raises(Problem):
        boundary.rasterize((50,70),[dict(mode="line",points=[[-1,5],[90,20]])])


def test_cache_exact_and_corrupt_fallback():
    rng=np.random.default_rng(22)
    sky=rng.uniform(.01,.11,(512,768,3)).astype("f")
    ref=sky*.83
    w=np.ones(sky.shape[:2],"f")
    w[-64:]=0
    args=(sky,ref,w,dict(matrix=np.eye(3).tolist()),1)
    controls=dict(sky_darkness=.2,sky_coolness=-.3,star_prominence=.1)
    cache=LayerCache()
    previews=[]
    zero=develop(*args,dict.fromkeys(CONTROLS,0.),cache=cache,key="a")
    assert not cache.hit
    warm=develop(*args,controls,cache=cache,key="a",preview=previews.append)
    assert cache.hit and previews[0].shape==sky.shape
    full=develop(*args,controls)
    for a,b in zip(warm[:2],full[:2]):
        assert np.array_equal(a,b)
    before=compose(*zero[:2],w)
    after=compose(*warm[:2],w)
    assert np.array_equal(before[w==0],after[w==0])
    assert not np.array_equal(before[w==1],after[w==1])
    cache.data["v"]=np.zeros_like(w)
    restored=develop(*args,controls,cache=cache,key="a")
    assert not cache.hit and np.array_equal(restored[0],full[0])
    develop(*args,controls,cache=cache,key="other")
    assert not cache.hit


@pytest.mark.parametrize("path,mime",[("/main.js","text/javascript"),("/style.css","text/css"),("/","text/html")])
def test_static_content_type(service,path,mime):
    async def probe():
        app=make_app(service,"127.0.0.1:8888","secret")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://127.0.0.1:8888") as client:
            with patch("starlette.responses.guess_type",return_value=("text/plain",None)):
                response=await client.get(path)
            assert response.status_code==200
            assert response.headers["content-type"]==mime+"; charset=utf-8"
            assert response.headers["x-content-type-options"]=="nosniff"
    asyncio.run(probe())


@pytest.mark.skipif(not shutil.which("node"),reason="Node.js is needed for the canvas tests")
def test_lightbox_controls():
    subprocess.run(["node",Path(__file__).with_name("lightbox_controls.cjs"),STATIC],check=True,timeout=15)


def test_http_guard(service):
    async def probe():
        url="http://127.0.0.1:8888"
        app=make_app(service,"127.0.0.1:8888","secret")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=url) as client:
            assert (await client.get("/state")).status_code==403
            assert (await client.post("/session",headers={"Origin":url,"Authorization":"Bearer secret"})).status_code==200
            data=(await client.get("/state")).json()
            assert data["state_version"]==0 and data["project_name"]=="草原"
            assert data["project_id"]=="p"
            assert (await client.get("/image/binding.json")).status_code==404
            assert (await client.get("/state",headers={"Host":"elsewhere"})).status_code==403
            assert (await client.post("/action",headers={"Origin":"http://elsewhere"})).status_code==403
            assert (await client.post("/action",headers={"Origin":url},json={"op":"manual","state_version":11})).status_code==409
    asyncio.run(probe())
    assert "project_name" not in read(service)
