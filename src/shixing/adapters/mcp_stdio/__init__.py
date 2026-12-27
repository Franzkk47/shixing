"""stdio boundary. The application owns projects, replay and job persistence."""
import asyncio
import json
import os
import sys
from typing import Protocol

import anyio
from jsonschema.exceptions import ValidationError
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from shixing.contracts.v01 import TOOLS, VERSION, validate


class Application(Protocol):
    async def execute(self, name: str, arguments: dict) -> dict:
        """Return a v0.1 envelope. Enqueue heavy work outside the protocol loop."""
        ...


def failure(name, code, message, fix):
    progress = dict(stage=None, done=None, total=None) if name == "job_control" else {}
    return dict(schema_version=VERSION, state="failed", summary_zh=message, job_id=None,
                result=None, error=dict(code=code, retryable=False, suggested_fix=fix), **progress)


async def dispatch(service, name, args):
    if name not in TOOLS:
        return failure(name, "UNKNOWN_TOOL", "未注册该工具。", "请重新读取工具列表。")
    try:
        validate(name, args)
    except (ValidationError, ValueError, TypeError, RecursionError):
        return failure(name, "INVALID_ARGUMENT", "参数与 v0.1 契约不符。",
                       "检查必填 ID、操作、调节范围、重复或冲突的帧及额外字段。")
    if service is None:
        return failure(name, "BACKEND_UNAVAILABLE", "本机未连接拾星应用服务，未执行操作。",
                       "接入本地 application 后重试，已有离线复核页可直接打开。")
    try:
        data = await service.execute(name, dict(args))
    except Exception:
        return failure(name, "BACKEND_ERROR", "应用服务异常，执行状态未知。",
                       "先查询原任务并检查本机日志，勿自动重复提交。")
    try:
        validate(name, data, response=True)
        if name == "job_control" and data["job_id"] != args["job_id"]:
            if data["job_id"] is not None or data["state"] != "failed":
                raise ValueError("different job")
    except Exception:
        return failure(name, "INVALID_BACKEND_RESPONSE", "应用服务返回不符合契约，结果未展示。",
                       "核查原任务和接口版本，勿自动重复提交。")
    return data


def make_server(service: Application | None = None, *, session_ids: dict | None = None):
    hint = "先用 get_project_state 核对灯箱选择与版本头，依赖选择时传 state_version。仅操作已由本机绑定的逻辑 ID，原片只读。"
    if service is None:
        hint += "应用服务未接入，八项操作当前不可用。"
    elif session_ids is not None:
        validate("scan_folder", {**session_ids, "request_id": "init"})
        hint += json.dumps({k: session_ids[k] for k in ("project_id", "source_id")})
        if hasattr(service,"transaction"):
            from shixing.adapters.local import history
            h=history(service)
            hint+=" 当前版本头和近期版本 "+json.dumps(dict(heads=h["heads"],versions=[
                {k:r[k] for k in ("revision_id","stack_id","parent","controls")} for r in h["versions"][-12:]]))
    server = Server("shixing", version="0.3.1", instructions=hint)

    @server.list_tools()
    async def list_tools():
        return [types.Tool(**t) for t in TOOLS.values()]

    # The SDK's default validation errors are text only. Validate both ways here.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        data = await dispatch(service, name, arguments)
        return types.CallToolResult(
            isError=data["state"] == "failed", structuredContent=data,
            content=[types.TextContent(type="text", text=json.dumps(data, ensure_ascii=False, allow_nan=False))])

    return server


async def serve(server, protocol):
    async with stdio_server(stdout=anyio.wrap_file(protocol)) as streams:
        await server.run(*streams, server.create_initialization_options())


def main(service: Application | None = None, *, session_ids: dict | None = None):
    """Process entry point only. Even native writes to fd 1 must not mix with MCP."""
    sys.stdout.flush()
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n") as protocol:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        asyncio.run(serve(make_server(service, session_ids=session_ids), protocol))
