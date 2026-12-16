"""Issue the supplied report inputs in empty, isolated workspaces."""

import argparse
import json
from contextlib import chdir, closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from artifacts.decision_425.periods import build as f
from artifacts.decision_426.periods.issue import scenarios
from tests import decision_fixture_421 as main


def generate(folder, name, group, spec):
    work = folder / name
    work.mkdir(parents=True)
    db = work / ".local/healthzip.sqlite3"
    with chdir(work), closing(f.Repository(db)) as repo:
        if group == "main":
            with patch.object(main, "inputs", return_value=spec):
                pack = main.build(repo, "A")
            reports = pack["reports"]
            f.save(work / "review.json", pack["review"])
        else:
            if name == "body":
                f.import_sleep(repo, datetime.fromisoformat("2026-11-26T18:00:00+08:00"), 405)
            else:
                f.make(repo, spec["rows"])
            reports = {}
        raw = f.independently(db)
        f.save(work / "raw.json", raw)
        f.save(work / "input.json", spec)
        for kind, cutoff in [
            ("week", f.WEEK_CUTOFF if group == "main" else spec.get("cutoff")),
            ("month", f.MONTH_CUTOFF if group != "week" else None),
        ]:
            if not cutoff:
                continue
            doc = reports.get(kind) or f.issue(repo, cutoff)[0]
            info = f.read_multi_period(repo, doc, fields=("observation_summary",))[
                "observation_summary"
            ]
            f.save(work / (kind + "-summary.json"), info)
            data = doc["markdown"].encode()
            (work / (kind + ".md")).write_bytes(data)
            f.save(
                work / (kind + ".json"),
                dict(
                    report=doc["report_id"],
                    version=doc["version"],
                    sha256=sha256(data).hexdigest(),
                    cutoff=cutoff,
                    brief=info.get("brief"),
                ),
            )
            assert f.load_report(repo, doc["report_id"])["markdown"].encode() == data
        assert raw == f.independently(db)
    print(name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    specs = json.loads(args.cases.read_text())
    items = {k: (g, v) for g in ("main", "week", "month") for k, v in specs[g].items()}
    for k, rows, prior in scenarios():
        if k in ("incline_prior", "two_prior", "peak", "valley", "again_prior", "both_up"):
            items[k] = ("month", dict(rows=rows, cutoff=prior))
    for k in ("empty", "body"):
        items[k] = ("week", dict(rows=[], cutoff=f.WEEK_CUTOFF))
    for k in args.names or items:
        generate(args.out.resolve(), k, *items[k])
