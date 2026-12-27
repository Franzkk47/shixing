"""The local config is trusted and never supplied by an MCP tool."""
import argparse
import asyncio
import json
from uuid import uuid4
from shixing.application.project import Project
from shixing.application.service import Service
from shixing.adapters.mcp_stdio import main as serve, dispatch
from shixing.contracts.v01 import TOOLS


async def wait(service, name, args):
    reply = await dispatch(service, name, args)
    while reply["state"] in ("queued", "running"):
        await asyncio.sleep(.15)
        reply = await dispatch(service, "job_control", dict(project_id=args["project_id"],
                               action="get", job_id=reply["job_id"]))
    return reply


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("action", choices=["init","develop","history","replay","import-mask","serve", "scan", "stack", "get", "cancel", *TOOLS])
    parser.add_argument("id", nargs="?")
    parser.add_argument("--png")
    parser.add_argument("--work")
    parser.add_argument("--request")
    parser.add_argument("--recursive", action="store_true")
    parser.add_argument("--params", type=json.loads, default={})
    ns = parser.parse_args()
    from shixing.application.project import Problem
    from .local import bind,develop,history
    try:
        if ns.action=="init":
            if not (ns.id and ns.work):
                parser.error("init SOURCE --work WORK")
            print(json.dumps(bind(ns.config,ns.id,ns.work),ensure_ascii=False,indent=2))
            return 0
        project = Project(ns.config)
        service = Service(project)
        if ns.action=="history":
            print(json.dumps(history(service),ensure_ascii=False,indent=2))
            return 0
        if ns.action in ("develop","replay"):
            if not ns.id or ns.request:
                parser.error("develop PLAN_ID or replay RECIPE. Use individual tools for --request.")
            print(json.dumps(asyncio.run(develop(service,wait,ns)),ensure_ascii=False,indent=2))
            return 0
    except (Problem,OSError,ValueError,KeyError) as exc:
        print(json.dumps(dict(code=getattr(exc,"code","LOCAL_ERROR"),message=str(exc)),ensure_ascii=False))
        return 1
    if ns.action == "import-mask":
        from shixing.application.masks import register
        from shixing.application.project import Problem
        if not ns.id or not ns.png:
            parser.error("import-mask PLAN_ID --png FILE")
        try:
            print(json.dumps(register(service, ns.id, ns.png, ns.params.get("exclude_ids",[]), ns.params.get("include_ids",[]))))
            return 0
        except Problem as issue:
            print(json.dumps(dict(code=issue.code, message=issue.message), ensure_ascii=False))
            return 1
    if ns.action == "serve":
        return serve(service, session_ids=project.ids)
    params = dict(ns.params, project_id=project.ids["project_id"], request_id=ns.request or uuid4().hex)
    name = ns.action
    if name == "get_project_state":
        params.pop("request_id")
    if name == "scan":
        name = "scan_folder"
        params.update(source_id=project.ids["source_id"], recursive=ns.recursive)
    elif name == "stack":
        name = "build_stack"
        params.update(plan_id=ns.id)
    elif name in ("get", "cancel"):
        params.update(action=name, job_id=ns.id)
        name = "job_control"
    reply = asyncio.run(wait(service, name, params))
    print(json.dumps(reply, ensure_ascii=False, indent=2))
    return int(reply["state"] != "succeeded")


if __name__ == "__main__":
    raise SystemExit(main())