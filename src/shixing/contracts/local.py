"""Local storage contracts. Do not send a manifest or a path map to MCP."""
import hashlib
import json
from jsonschema import Draft202012Validator
from .v01 import ID, TEXT, COUNT, NUMBER, ERROR, GROUP, VERSION, array, obj, nullable, choice

ENGINE = "scan-1.1"
META = obj(model=TEXT, orientation=choice(*map(str, range(1, 9))), width=COUNT, height=COUNT,
           exposure=NUMBER, aperture=NUMBER, iso=NUMBER, focal=NUMBER, timestamp=TEXT)
PAIR = obj(dx=NUMBER, dy=NUMBER, response=NUMBER, gap_seconds=NUMBER, boundary=nullable(TEXT))
EVIDENCE = obj(row=COUNT, column=COUNT, relative_change=NUMBER, affected_tiles=COUNT)
FRAME = obj(frame_id=ID, digest=TEXT, meta=nullable(META), time_status=choice("exif", "tie", "unknown"),
            neighbor_ids=array(ID, 0, True), flags=array(TEXT), evidence=nullable(EVIDENCE), pair=nullable(PAIR), decision=TEXT)
BASE = dict(schema_version={"const": VERSION}, engine={"const": ENGINE}, manifest_id=ID)
PLAN = obj(**BASE, plan_id=ID, group_id=ID, ordered_ids=array(ID, 3, True), reference_id=ID)
MANIFEST = obj(**BASE, frames=array(FRAME), groups=array(obj(**GROUP["properties"],
               members=array(ID, 1, True), reference_id=nullable(ID))), duplicates=COUNT)
SCHEMAS = {"manifest": MANIFEST, "plan": PLAN, "error": ERROR}


def canonical(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def uid(prefix, data):
    return prefix + "_" + hashlib.sha256(canonical(data).encode()).hexdigest()[:32]


def check(kind, data):
    Draft202012Validator(SCHEMAS[kind]).validate(data)
    return data