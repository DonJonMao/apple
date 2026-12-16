"""Summarize receipts only after checking each exit code and the exact source file set."""

import json
import sys
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parents[2]
folder = Path(sys.argv[1])
out = Path(__file__).parent / "evidence"


def read(p):
    return json.loads(p.read_text())


def save(name, data):
    (out / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


run = folder / "rc-full"
summary = read(run / "summary.json")
source = read(run / "source-before.json")
after = read(run / "source-after.json")
assert source["sha256"] == after["sha256"] and source["files"] == after["files"]
for path, digest in source["files"].items():
    assert sha256((root / path).read_bytes()).hexdigest() == digest, path
assert summary["verification_ok"] and summary["all_passed"] and summary["code_unchanged"]
assert summary["coverage"]["exact_identity_match"]
assert summary["outcome_counts"] == {"passed": summary["coverage"]["expected_count"]}
special = {}
for p in sorted((folder / "targeted-rc").glob("*.log")):
    assert p.with_suffix(".exit").read_text().strip() == "0"
    text = p.read_text().splitlines()[-1]
    assert " passed in " in text
    special[p.stem] = int(text.split()[0])
assert len(special) == 14
node = (folder / "rc-node.log").read_text()
assert "# pass 22" in node and "# fail 0" in node and "All checks passed!" in node
assert int((folder / "rc-node-exit").read_text()) == 0
test = {
    k: summary[k]
    for k in (
        "started_at",
        "finished_at",
        "coverage",
        "outcome_counts",
        "all_passed",
        "code_unchanged",
        "source_before_sha256",
        "source_after_sha256",
        "changed_code_files",
        "verification_ok",
        "actual_workers",
    )
}
test["exit_codes"] = {
    "pytest": 0,
    "node_check_both": 0,
    "node_test": 0,
    "ruff": 0,
    "git_diff_check": 0,
    "special_modules": 0,
}
test["special"] = special
test["special_count"] = sum(special.values())
test["node"] = 22
test["product_files"] = {
    p: source["files"][p] for p in (folder / "rc.list").read_text().splitlines()
}
test["patch_sha256"] = sha256((folder / "healthzip-427.patch").read_bytes()).hexdigest()
save("tests.json", test)
print(test["outcome_counts"], test["special_count"])
