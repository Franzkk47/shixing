"""Single source for tools/list, runtime validation and offline JSON export."""
import json
from jsonschema import Draft202012Validator

VERSION = "0.1"
ID = {"type": "string", "pattern": r"^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}(?![\s\S])", "maxLength": 128}
REF = {"type": "string", "maxLength": 512,
       "pattern": r'^(?!.*(?:^|/)\.{1,2}(?:/|$))[^/\\:%?#\x00-\x1f]+(?:/[^/\\:%?#\x00-\x1f]+)*(?![\s\S])'}
TEXT = {"type": "string", "minLength": 1}
COUNT = {"type": "integer", "minimum": 0}
BOOL = {"type": "boolean"}
NULL = {"type": "null"}
NUMBER = {"type": "number"}


def obj(optional=(), **fields):
    return {"type": "object", "properties": fields, "additionalProperties": False,
            "required": [k for k in fields if k not in optional]}


def array(item, minimum=0, unique=False):
    return {"type": "array", "items": item, "minItems": minimum, "uniqueItems": unique}


def nullable(schema):
    return {"anyOf": [schema, NULL]}


def choice(*values):
    return {"type": "string", "enum": list(values)}


def request(optional=(), **fields):
    return obj(optional, project_id=ID, request_id=ID, **fields)


def when(key, value, then, otherwise=None):
    condition = {"if": {"properties": {key: {"const": value}}}, "then": then}
    if otherwise is not None:
        condition["else"] = otherwise
    return condition


CONTROLS = ("sky_darkness", "sky_coolness", "star_prominence")
VALUE = {**NUMBER, "minimum": -1, "maximum": 1}
CONTROL_SET = obj(**dict.fromkeys(CONTROLS, VALUE))
SUBSET = {**CONTROL_SET, "required": []}
IDS = array(ID, unique=True)
FORMAT = choice("jpg", "tiff16", "recipe")
INPUT = {
    "scan_folder": request(["recursive"], source_id=ID, recursive={**BOOL, "default": False}),
    "build_stack": request(["include_ids", "exclude_ids", "mask_id", "sky_mode"], plan_id=ID, sky_mode=choice("auto","all_sky"),
                           include_ids=IDS, exclude_ids=IDS, mask_id=ID),
    "job_control": {**request(["request_id"], job_id=ID, action=choice("get", "cancel")),
                    **when("action", "cancel", {"required": ["request_id"]})},
    "render_look": request(["preset", "controls"], stack_id=ID, controls=SUBSET,
                           preset={**choice("natural_field"), "default": "natural_field"}),
    "adjust_look": {
        **request(["delta", "child_id"], base_revision_id=ID,
                  action=choice("patch", "undo", "redo"), delta={**SUBSET, "minProperties": 1}, child_id=ID),
        "allOf": [when("action", "patch", {"required": ["delta"]}, {"not": {"required": ["delta"]}}),
                  when("action", "redo", {}, {"not": {"required": ["child_id"]}})]},
    "compare_versions": request(["view"], left_id=ID, right_id=ID, view=choice("wipe", "side_by_side")),
    "export_master": request(revision_id=ID, formats=array(FORMAT, 1, True)),
}
INPUT["get_project_state"] = obj(project_id=ID)
for operation in ("build_stack","render_look","adjust_look","compare_versions","export_master"):
    INPUT[operation]["properties"]["state_version"] = COUNT
STATUS = choice("pass", "warn", "fail", "unknown")
CHECK = {**obj(name=ID, value=nullable(NUMBER), unit={"type": "string"}, sample_count=COUNT,
               status=STATUS, reason=TEXT, suggested_fix={"type": "string"}),
         **when("status", "unknown", {"properties": {"value": NULL}})}
QC = obj(status=STATUS, checks=array(CHECK))
GROUP = {**obj(group_id=ID, frame_count=COUNT, plan_id=nullable(ID), recommended_count=COUNT,
               flags=array(TEXT), reasons=array(TEXT)),
         **when("plan_id", None, {"properties": {"reasons": {"minItems": 1}}})}
FILE = obj(asset_id=ID, relative_path=REF, format=FORMAT, digest=TEXT)
RESULT = {
    "scan_folder": obj(manifest_id=ID, groups=array(GROUP), review_ref=REF, frames_ref=REF),
    "build_stack": obj(stack_id=ID, reference_id=ID, used_ids=array(ID, 1, True),
                       rejected=array(obj(frame_id=ID, reason=TEXT)), coverage_ref=REF,
                       qc=QC, effective_plan_id=ID),
    "render_look": obj(revision_id=ID, recipe_ref=REF, preview_ref=REF, crops_ref=REF, review_ref=REF, qc=QC),
    "adjust_look": obj(revision_id=ID, parent_id=nullable(ID),
                       changed_fields=array(choice(*CONTROLS), unique=True),
                       effective_controls=CONTROL_SET, preview_ref=REF, review_ref=REF, qc=QC),
    "compare_versions": {**obj(review_ref=REF, crop_refs=array(REF), geometry_match=BOOL,
                               metrics_delta=array(obj(name=ID, delta=NUMBER, unit={"type": "string"})),
                               unavailable=array(TEXT)),
                         **when("geometry_match", False, {"properties": {
                             "crop_refs": {"maxItems": 0}, "unavailable": {"minItems": 1}}})},
    "export_master": obj(files=array(FILE, 1), provenance_ref=REF, qc=QC),
}
SELECTION = obj(group_id=nullable(ID), plan_id=nullable(ID), include_ids=IDS, exclude_ids=IDS,
                effective_ids=IDS, reference_id=nullable(ID), mask_id=nullable(ID),
                sky_mode=choice("auto","all_sky"), boundary=choice("none","auto","manual","required","all_sky"))
RESULT["get_project_state"] = obj(
    project_id=ID, source_id=ID, state_version=COUNT, manifest_id=nullable(ID), groups=array(GROUP),
    selection=SELECTION, viewing_revision_id=nullable(ID), preferred_revision_id=nullable(ID),
    heads=array(obj(stack_id=ID, revision_id=ID)),
    versions=array(obj(stack_id=ID, revision_id=ID, parent_id=nullable(ID), controls=CONTROL_SET)),
    tasks=array(obj(job_id=ID, tool=ID, state=ID, stage=nullable(TEXT), done=nullable(COUNT),
                    total=nullable(COUNT), cancel_requested=BOOL)))
ERROR = obj(code=ID, retryable=BOOL, suggested_fix=TEXT)


def output(name):
    poll = name == "job_control"
    result = {"oneOf": [v for k,v in RESULT.items() if k!="get_project_state"]} if poll else RESULT[name]
    progress = dict(stage=nullable(TEXT), done=nullable(COUNT), total=nullable(COUNT)) if poll else {}
    states = ["queued", "succeeded", "failed", "cancelled"] + (["running"] if poll else [])
    if name=="get_project_state":
        states=["succeeded","failed"]
    return {
        **obj(schema_version={"const": VERSION}, state=choice(*states), summary_zh=TEXT,
              job_id=nullable(ID), result=nullable(result), error=nullable(ERROR), **progress),
        "allOf": [
            when("state", "succeeded", {"properties": {"result": {"type": "object"}}},
                 {"properties": {"result": NULL}}),
            when("state", "failed", {"properties": {"error": {"type": "object"}}},
                 {"properties": {"error": NULL}}),
            *[when("state", s, {"properties": {"job_id": ID}}) for s in ("queued", "running")],
        ],
    }


DESCRIPTIONS = {
    "get_project_state": "只读查询当前分组、灯箱勾选、边界、浏览/偏好版本、版本头和活动任务。依赖选择时传最新 state_version，过期须重新确认。",
    "scan_folder": "只读扫描已绑定的来源，给出分组与推荐理由。只查看时到此为止。",
    "build_stack": "仅在明确授权且组别唯一时执行单组计划，不跨组。仅在明确确认全天空后可选 all_sky。",
    "job_control": "查询或按授权取消任务。结果直接为原操作结果。",
    "render_look": "从指定母版生成自然版，controls 为已验证的绝对值子集。",
    "adjust_look": "在指定版本上做相对调节或移动版本头。分叉重做要选子版本。",
    "compare_versions": "指定帧或版本对比指定版本，几何不匹配只并排。",
    "export_master": "按明确授权导出指定版本和格式，保留旧文件。",
}
TOOLS = {k: dict(name=k, description=DESCRIPTIONS[k], inputSchema=v, outputSchema=output(k))
         for k, v in INPUT.items()}
VALIDATORS = {(name, key): Draft202012Validator(tool[key]) for name, tool in TOOLS.items()
              for key in ("inputSchema", "outputSchema")}


def validate(name, data, *, response=False):
    # Also reject NaN, infinities and invalid Unicode in either direction.
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    VALIDATORS[name, "outputSchema" if response else "inputSchema"].validate(data)
    if not response and name == "build_stack":
        if data.get("mask_id") and data.get("sky_mode")=="all_sky":
            raise ValueError("choose mask or sky")
        if set(data.get("include_ids", ())).intersection(data.get("exclude_ids", ())):
            raise ValueError("overlapping frames")
    if response and name == "job_control" and data["done"] is not None and data["total"] is not None:
        if data["done"] > data["total"]:
            raise ValueError("invalid progress")


if __name__ == "__main__":
    print(json.dumps(list(TOOLS.values()), ensure_ascii=False, indent=2))
