"""Regenerate synthetic baseline at 9b0b3a0. This is a diagnostic, not a pass gate."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--repo", type=Path, default=Path.cwd())
parser.add_argument("--out", type=Path, required=True)
a = parser.parse_args()
repo = a.repo.resolve()
out = a.out.resolve()
scripts = Path(__file__).resolve().parent / "scripts"
if not (repo / "tests/integration/test_monthly_multibody_scope.py").is_file():
    raise SystemExit("Provide the local repository with the v3 cross-target tests")
out.mkdir(parents=True, exist_ok=False)
env = dict(os.environ)
env["PYTHONPATH"] = os.pathsep.join(
    [str(repo / "src"), str(repo), env.get("PYTHONPATH", "")]
)
env["PYTHONUTF8"] = "1"
env["PYTHONDONTWRITEBYTECODE"] = "1"


def run(script, log, *args, wd=repo):
    with (out / log).open("w", encoding="utf-8") as fp:
        subprocess.run(
            [sys.executable, str(scripts / script), *map(str, args)],
            cwd=wd,
            env=env,
            stdout=fp,
            check=True,
        )
    print("Ran", script, flush=True)


def get(f):
    return json.loads((out / f).read_text(encoding="utf-8"))


run("run_month_check.py", "core.log", out / "run1")
run("run_boundaries.py", "boundary.log", out / "bound1")
run("verify_rows.py", "rows.json", wd=out)
run("cross_cases.py", "cross.log", out / "cross")
run("monthly_scope_probe.py", "scope.json")
run("monthly_timeline_probe.py", "timeline.json")
run("check_pretraining.py", "pretraining.json")
rows = get("rows.json")
cross = get("cross/receipt.json")
summary = {
    "synthetic_only": True,
    "new_external_model_calls": 0,
    "reports": rows["reports"] + len(cross),
    "rows_checked": rows["key_rows"] + sum(v["rows"] for v in cross.values()),
    "cross_status": {k: v["status"] for k, v in cross.items()},
    "controlled_results": {
        k: [v["status"], v["headline"]] for k, v in get("scope.json")["checks"].items()
    },
    "timeline_results": {
        k: [r["status"] for r in v["runs"]]
        for k, v in get("timeline.json")["cases"].items()
    },
    "pretraining_cases": len(get("pretraining.json")),
}
(out / "summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
)
print(json.dumps(summary, ensure_ascii=False, indent=2))
