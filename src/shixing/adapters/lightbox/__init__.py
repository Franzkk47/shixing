"""Loopback-only photo viewer. Never expose the work directory or path map."""
import json
import re
import secrets
import shutil
import time
from pathlib import Path
from uuid import uuid4
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, Response
from jsonschema.exceptions import ValidationError
from starlette.routing import Route
from shixing.application import boundary,space,state
from shixing.application.project import Problem,safe

STATIC=Path(__file__).parent
# Windows registry MIME associations can label JavaScript as text/plain.
STATIC_TYPES={"/":"text/html", "/main.js":"text/javascript", "/style.css":"text/css"}
ITEM=r"(?:j|c)_[0-9a-f]{32}"
PHOTO=re.compile(ITEM+r"/(?:(?:current|reference|original|previous|preview|left|right)\.jpg|support\.png|crops\.json|f_[0-9a-f]{64}\.jpg)")
MASK=re.compile(r"mask_[0-9a-f]{32}\.png")


def storage(root):
    total=0
    for item in root.iterdir():
        try:
            if safe(item) and item.is_file():
                total+=item.stat().st_size
            elif safe(item) and item.is_dir():
                total+=sum(p.stat().st_size for p in item.iterdir() if p.is_file() and safe(p))
        except OSError:
            continue
    free=shutil.disk_usage(root).free
    return dict(used=total,free=free)


def make_app(service,authority,token):
    root=service.project.work
    cookie="sx_"+secrets.token_hex(8)
    session=secrets.token_hex(32)
    origin="http://"+authority
    disk=[0,None,None]

    def status(request):
        with service.readonly() as db:
            data=state.snapshot(service,db,web=True)
            scan=data["scan"]
            update=time.monotonic()>=disk[0] or scan!=disk[1]
            if update and scan:
                recursive,payload=db.execute("SELECT recursive,payload FROM scans WHERE job=?",(scan,)).fetchone()
                record=json.loads(payload)
        if update:
            info=storage(root)
            if scan:
                plan=record.get("space") or space.project_estimate(service.project,record,bool(recursive))
            else:
                plan=space.project_estimate(service.project)
            info["low"]=info["free"]<(plan["minimum"] if plan else 5*space.GIB)
            info["estimate"]=space.describe(plan,info["free"])
            disk[:]=[time.monotonic()+10,scan,info]
        data["disk"]=disk[2]
        for t in data["tasks"]:
            if t["stage"] in ("preview","review") and (root/t["job_id"]/"preview.jpg").is_file():
                data["preview"]=t["job_id"]
        return JSONResponse(data)

    def frames(request):
        with service.readonly() as db:
            scan,data=state.latest(db)
        if not data:
            return JSONResponse(dict(scan=None,groups=[]))
        m=data["manifest"]
        rows={f["frame_id"]:dict(id=f["frame_id"],decision=f["decision"],flags=f["flags"],
                                 thumbnail=(root/scan/(f["frame_id"]+".jpg")).is_file())
              for f in m["frames"]}
        plans={p["plan_id"]:p["ordered_ids"] for p in data["plans"]}
        return JSONResponse(dict(scan=scan,groups=[dict(plan=g["plan_id"],reasons=g["reasons"],
            recommended=plans.get(g["plan_id"],[]),frames=[rows[k] for k in g["members"]])
            for g in m["groups"]]))

    def thumb(request):
        import cv2
        import numpy as np
        job=request.path_params["job"]
        if not re.fullmatch(ITEM,job):
            return Response(status_code=404)
        path=root/job/"current.jpg"
        if not path.is_file() or path.resolve()!=path or not safe(path.parent) or not safe(path):
            return Response(status_code=404)
        img=cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_REDUCED_COLOR_8)
        if img is None:
            return Response(status_code=404)
        h,w=img.shape[:2]
        img=cv2.resize(img,(max(1,round(240*w/max(w,h))),max(1,round(240*h/max(w,h)))),interpolation=cv2.INTER_AREA)
        return Response(cv2.imencode(".jpg",img)[1].tobytes(),media_type="image/jpeg")

    def asset(request):
        name=request.path_params["name"]
        if not (PHOTO.fullmatch(name) or MASK.fullmatch(name)):
            return JSONResponse({},404)
        p=root/name
        if not p.is_file() or not safe(p) or not safe(p.parent) or p.resolve()!=p:
            return JSONResponse({},404)
        return FileResponse(p)

    async def action(request):
        try:
            body=bytearray()
            async for chunk in request.stream():
                if len(body)+len(chunk)>1600000:
                    return JSONResponse({"message":"笔迹过多，请分段简化。"},413)
                body.extend(chunk)
            a=json.loads(body)
            op=a["op"]
            if op=="cancel":
                reply=await service.execute("job_control",dict(project_id=service.project.ids["project_id"],
                    job_id=a["job_id"],action="cancel",request_id=uuid4().hex))
                return JSONResponse(dict(message=reply["summary_zh"]))
            v=a["state_version"]
            if op=="select":
                await run_in_threadpool(boundary.preflight,service,v,a["plan_id"],a["include_ids"],a["exclude_ids"])
            elif op in ("manual","all_sky"):
                await run_in_threadpool(boundary.confirm,service,v,op,a.get("strokes"))
            elif op in ("viewing_revision_id","preferred_revision_id"):
                await run_in_threadpool(state.set_version,service,v,op,a["rev"])
            else:
                raise ValueError
            return JSONResponse({"message":"已同步到本机项目"})
        except Problem as e:
            return JSONResponse(dict(code=e.code,message=e.message),409)
        except (ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,ValidationError):
            return JSONResponse(dict(message="参数无效，请重新选择。"),400)
        except OSError:
            return JSONResponse(dict(message="素材或工作目录不可用，请重新检查。"),409)

    def start(request):
        if not secrets.compare_digest(request.headers.get("authorization","").encode(),("Bearer "+token).encode()):
            return JSONResponse({},403)
        response=JSONResponse({"ok":True})
        response.set_cookie(cookie,session,httponly=True,samesite="strict")
        return response

    def static(request):
        path=request.url.path
        return FileResponse(STATIC/(path[1:] or "index.html"),media_type=STATIC_TYPES[path])

    app=Starlette(routes=[Route(path,static) for path in STATIC_TYPES]+[
        Route("/session",start,methods=["POST"]), Route("/state",status), Route("/frames",frames),
        Route("/thumb/{job}",thumb), Route("/image/{name:path}",asset),Route("/action",action,methods=["POST"])])

    async def protect(request,call_next):
        if (request.headers.get("host")!=authority or request.headers.get("origin",origin)!=origin
                or request.method=="POST" and request.headers.get("origin")!=origin):
            return JSONResponse({},403)
        if request.url.path!="/session" and request.url.path not in STATIC_TYPES:
            if not secrets.compare_digest(request.cookies.get(cookie,"").encode(),session.encode()):
                return JSONResponse({},403)
        res=await call_next(request)
        res.headers.update({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
            "Referrer-Policy":"no-referrer","Content-Security-Policy":
            "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})
        return res
    from starlette.middleware.base import BaseHTTPMiddleware
    app.add_middleware(BaseHTTPMiddleware,dispatch=protect)
    return app
