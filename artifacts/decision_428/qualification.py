"""Issue the same 60 kg case with matched or changed actual rest in isolated copies."""

import json
import sys
from contextlib import chdir, closing
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from artifacts.decision_427.input import replay
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests.report_fixture_421 import BENCH, issue


def check(repo, rest, last):
    spec = deepcopy(replay.CASES["main"]["baseline"])
    for entry in spec["history"]:
        for point in entry["sets"].get(BENCH, [])[1:]:
            point.update(rest_recorded_s=rest, rest_recorded_method="manual")
    with patch.dict(replay.CASES["main"], baseline=spec):
        replay.follow(repo, True, True, last)
    doc, data = issue(repo, "2026-12-06T14:00:00+08:00")
    a, = (a for a in data["actions"] if a["exercise_id"] == BENCH and a["set_position"] == 4
          and a.get("prior_observation"))
    pair = a["followup"]
    assert (pair["before"], pair["after"]) == (6, last)
    assert a["status"] == ({8: "observed_rise", 6: "observed_level", 5: "observed_fall"}[last]
                           if rest == 180 else "observed_under_changed_conditions")
    refs = data["graph"]["scopes"][0]["followup_focus"]["refs"]
    raw = replay.fixtures.independently(repo.path)
    points = [data["graph"]["marks"][uid] for uid in refs]
    assert [p["rest_seconds"] for p in points] == [rest, 180]
    assert [raw[i]["reps"] for i in refs] == [6, last]
    assert all(p["set_started_at"] and raw[i]["revision"] == p["revision"]
               for i, p in zip(refs, points, strict=True))
    assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
    return dict(id=doc["report_id"], version=doc["version"], brief=data["brief"], refs=refs,
                points=points, status=a["status"], sha256=sha256(doc["markdown"].encode()).hexdigest())


if __name__ == "__main__":
    target = Path(sys.argv[1]).resolve()
    results = []
    for rest, last in [(180, 8), (180, 5), (180, 6), (165, 8), (165, 5)]:
        with TemporaryDirectory() as tmp, chdir(tmp), closing(Repository(Path(tmp) / "s.db")) as r:
            results.append(check(r, rest, last))
    with target.open("x") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
        f.write("\n")
