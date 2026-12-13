"""4.22 must hand the still valid question to the correct group."""
import json, sys
from pathlib import Path
r=json.loads((Path(sys.argv[1])/'blank.json').read_text())
assert "保持" in r["week"]["action"] and [a["reps"] for a in r["actuals"]] == [8,10]
assert '上斜' in r["pre"]["action"] and '保持' in r["pre"]["action"], r["pre"]["action"]
later = r["pre"]["later_observation"]
assert later["records"][-1]["id"]==r["actuals"][-1]["set_uuid"]
assert later["records"][-2]["id"]==r["actuals"][-2]["set_uuid"]
assert later["instance_id"]!=r["pre"]["instance_id"] and later["set_position"]==1
print("ok")
