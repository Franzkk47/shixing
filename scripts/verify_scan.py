"""Offline regression. Use an already bound source. Never rename or write RAWs."""
from pathlib import Path
import json, hashlib, random, sys, time
from shixing.application.project import Project
from shixing.engine.scan import analyze

project = Project(sys.argv[1])
d = project.work / json.loads(Path(sys.argv[2]).read_text("utf-8-sig"))["job_id"]
def read(name):
    return json.loads((d/name).read_text("utf8"))

inputs = project.inputs()
random.Random(37).shuffle(inputs)
m,p,_ = analyze([(f"重命名 样本 {i}.aRw", file) for i,(_,file) in enumerate(inputs)])
assert m == read("manifest.json") and p == read("plans.json")
assert not list(d.glob("*.npy")) and not list(d.glob("*.tif"))
assert set(read("local_paths.json")) == {r["frame_id"] for r in m["frames"]}
if len(sys.argv) > 3:
    before = json.loads(Path(sys.argv[3]).read_text("utf8"))
    assert before == {name: hashlib.sha256(file.read_bytes()).hexdigest() for name,file in inputs}
for f in d.glob("*.jpg"):
    assert f.stat().st_size > 0 and f.name in (d/"review.html").read_text("utf8")
print("Replay OK", d, len(m["frames"]), len(p), [g["frame_count"] for g in m["groups"]])
print("Time sequences", [i for i,r in enumerate(m["frames"]) if not i or m["frames"][i-1]["frame_id"] not in r["neighbor_ids"]])