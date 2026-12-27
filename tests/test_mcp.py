import asyncio
import json
from pathlib import Path
import subprocess
import sys
import os
import tempfile
import unittest

from jsonschema import Draft202012Validator, ValidationError
from shixing.adapters.mcp_stdio import dispatch
from shixing.contracts.v01 import TOOLS, validate

ROOT = Path(__file__).resolve().parents[1]
BASE = dict(project_id="p", request_id="r")
ARGS = dict(scan_folder=dict(source_id="s"), build_stack=dict(plan_id="p"),
            job_control=dict(job_id="j", action="get"), render_look=dict(stack_id="s"),
            adjust_look=dict(base_revision_id="r", action="patch", delta={"sky_coolness": -0.1}),
            compare_versions=dict(left_id="a", right_id="b"),
            export_master=dict(revision_id="r", formats=["jpg"]), get_project_state={})


class ContractTests(unittest.TestCase):
    def test_schemas(self):
        self.assertEqual(set(ARGS), set(TOOLS))
        snapshot = (ROOT / "docs/tools.v0.1.json").read_text("utf8")
        self.assertEqual(json.loads(snapshot), list(TOOLS.values()))
        for name, tool in TOOLS.items():
            for key in ("inputSchema", "outputSchema"):
                Draft202012Validator.check_schema(tool[key])
            with self.assertRaises(ValidationError):
                validate(name, dict(BASE, **ARGS[name], extra=True))
        for name, params in [
            ("adjust_look", dict(action="patch", base_revision_id="a", delta={})),
            ("adjust_look", dict(action="undo", base_revision_id="a", delta={"sky_darkness": 0})),
            ("build_stack", dict(plan_id="p", include_ids=["a"], exclude_ids=["a"])),
            ("export_master", dict(revision_id="r", formats=["jpg", "jpg"])),
            ("render_look", dict(stack_id="s", track_ids=[])),
            ("render_look", dict(stack_id="s", controls={"sky_coolness": float("nan")})),
            ("render_look", dict(stack_id="s", controls={"sky_darkness": 2})),
        ]:
            with self.assertRaises((ValidationError, ValueError)):
                validate(name, {**BASE, **params})
        with self.assertRaises(ValidationError):
            validate("job_control", dict(project_id="p", job_id="j", action="cancel"))

    def test_injection(self):
        # Synthetic protocol fixtures only. No engine.
        class Stub:
            async def execute(self, name, arguments):
                if arguments["request_id"] == "bad":
                    raise RuntimeError("private data")
                return self.payload

        stub = Stub()
        args = {**BASE, **ARGS["scan_folder"]}
        stub.payload = dict(schema_version="0.1", state="queued", job_id="j",
                            summary_zh="合成协议样例", result=None, error=None)
        self.assertEqual(asyncio.run(dispatch(stub, "scan_folder", args)), stub.payload)
        stub.payload.update(state="succeeded", result=dict(manifest_id="m", groups=[],
                                                           frames_ref="frames.json", review_ref="复核 页.html"))
        self.assertEqual(asyncio.run(dispatch(stub, "scan_folder", args)), stub.payload)
        stub.payload["result"]["frames_ref"] = "../private"
        self.assertEqual(asyncio.run(dispatch(stub, "scan_folder", args))["error"]["code"],
                         "INVALID_BACKEND_RESPONSE")
        result = asyncio.run(dispatch(stub, "scan_folder", dict(args, request_id="bad")))
        self.assertEqual(result["error"]["code"], "BACKEND_ERROR")
        self.assertNotIn("private", str(result))

    def test_poll_and_success_shapes(self):
        qc = dict(status="unknown", checks=[])
        results = dict(
            scan_folder=dict(manifest_id="m", groups=[], review_ref="review.html", frames_ref="frames.json"),
            build_stack=dict(stack_id="s", reference_id="a", used_ids=["a"], rejected=[],
                             coverage_ref="coverage.png", qc=qc, effective_plan_id="p"),
            render_look=dict(revision_id="r", recipe_ref="recipe.json", preview_ref="p.jpg",
                             crops_ref="c.json", review_ref="review.html", qc=qc),
            adjust_look=dict(revision_id="r", parent_id=None, changed_fields=[], preview_ref="p.jpg",
                             effective_controls=dict(sky_coolness=0, sky_darkness=0, star_prominence=0),
                             review_ref="review.html", qc=qc),
            compare_versions=dict(review_ref="review.html", crop_refs=[], geometry_match=False,
                                  metrics_delta=[], unavailable=["合成协议测试，无几何映射"]),
            export_master=dict(files=[dict(asset_id="a", relative_path="a.jpg", format="jpg",digest="fixture")],
                               provenance_ref="p.json", qc=qc))
        for name, result in results.items():
            data = dict(schema_version="0.1", state="succeeded", job_id="j",
                        summary_zh="仅校验协议结构", result=result, error=None)
            validate(name, data, response=True)
            poll = dict(data, stage="end", done=1, total=1)
            validate("job_control", poll, response=True)
            with self.assertRaises(ValidationError):
                validate("job_control", dict(poll, result=data), response=True)
            with self.assertRaises(ValidationError):
                validate(name, dict(data, result=dict(result, extra="x")), response=True)
        with self.assertRaises(ValidationError):
            validate("job_control", dict(poll, state="running"), response=True)

    def test_stdio(self):
        with tempfile.TemporaryDirectory(prefix="中文 工作目录 ") as cwd, subprocess.Popen(
                [sys.executable, "-X", "utf8", "-m", "shixing.adapters.mcp_stdio"],
                env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, cwd=cwd, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, encoding="utf8") as process:
            def rpc(method, params, ident=None):
                msg = dict(jsonrpc="2.0", method=method, params=params)
                if ident is not None:
                    msg["id"] = ident
                process.stdin.write(json.dumps(msg) + "\n")
                process.stdin.flush()
                if ident is not None:
                    response = json.loads(process.stdout.readline())
                    self.assertEqual(response["id"], ident)
                    return response["result"]

            hello = rpc("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                        clientInfo=dict(name="probe", version="1")), 1)
            self.assertEqual(hello["protocolVersion"], "2025-11-25")
            rpc("notifications/initialized", {})
            tools = rpc("tools/list", {}, 2)["tools"]
            self.assertEqual([t["name"] for t in tools], list(ARGS))
            for t in tools:
                for key, value in TOOLS[t["name"]].items():
                    self.assertEqual(t[key], value)
            for n, (name, params) in enumerate(ARGS.items(), 3):
                args = {**BASE, **params}
                if name in ("job_control","get_project_state"):
                    del args["request_id"]
                out = rpc("tools/call", dict(name=name, arguments=args), n)
                self.assertTrue(out["isError"])
                data = out["structuredContent"]
                self.assertEqual(json.loads(out["content"][0]["text"]), data)
                validate(name, data, response=True)
                self.assertEqual(data["error"]["code"], "BACKEND_UNAVAILABLE")
            for i, (name, code) in enumerate([("render_look", "INVALID_ARGUMENT"),
                                              ("detect_tracks", "UNKNOWN_TOOL")], 10):
                out = rpc("tools/call", dict(name=name, arguments={}), i)
                self.assertEqual(out["structuredContent"]["error"]["code"], code)
            process.stdin.close()
            self.assertEqual(process.wait(timeout=8), 0)
            self.assertEqual(process.stdout.read(), "")
