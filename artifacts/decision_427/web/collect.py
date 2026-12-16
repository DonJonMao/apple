"""Verify the two synthetic browser runs and retain only review evidence."""

import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
B = {"eight", "five", "early"}
HEADS = {
    "baseline",
    "break",
    "plateau_easier",
    "plateau_harder_stable",
    "step",
    "step_plateau",
    "step_rebound",
    "m01",
    "one_higher",
    "incline_prior",
    "two_prior",
    *B,
}


def selected(stage, name, period, width, flags):
    if width == 320:
        return ["first.png"] if stage == "new" and name == "baseline" and period == "week" else []
    if width != 390:
        return []
    if name in B:
        return ["first.png", "download.md"] + (["action.png"] if stage == "new" else [])
    if "menu" in flags:
        return ["landing.png"] if period == "month" and stage == "new" else []
    paths = ["first.png"] if name in HEADS and (name != "m01" or period == "month") else []
    if name == "break":
        paths.append("last.png")
    if stage == "new":
        if name == "baseline":
            paths.extend(
                ["held.png", "aligned.png", "action.png"]
                if period == "week"
                else ["distribution.png", "total4.png", "final-set.png"]
            )
        if name == "step":
            paths.append("limit0.png")
        if name == "longtie":
            paths.append("plain.png")
        if name in {"rpe", "qualified", "empty", "opposed"} and (
            name != "opposed" or period == "week"
        ):
            paths.append("first.png")
    return paths


def parse(home, stage, token):
    case, width, period, *flags = token.split(":")
    path = Path(case) / (period + "-" + width + "".join("-" + flag for flag in flags))
    source = home / "web" / ("old" if stage == "old" else "final") / path
    if stage == "new" and case == "break" and (home / "web" / "rc" / path / "result.json").exists():
        source = home / "web" / "rc" / path
    proof = json.loads((source / "result.json").read_text())
    assert (
        proof["read_only"]
        and not proof["errors"]
        and not proof["small_targets"]
        and not proof["overflow"]
    )
    root = home / ("old" if stage == "old" else "signed")
    if source.is_relative_to(home / "web" / "rc"):
        root = home / "rc-signed"
    if case in B:
        root = home / "follow" / ("old" if stage == "old" else "final")
    original = root / case
    raw = json.loads((original / "raw.json").read_text())
    assert len(raw) == proof["records"]
    if proof["entry"] == "saved":
        meta = json.loads((original / (period + ".json")).read_text())
        assert meta["report"] == proof["id"]
        assert meta["sha256"] == proof["download"]["sha256"]
    if case in B:
        for before in ("week", "month"):
            meta = json.loads((original / (before + ".json")).read_text())
            assert proof["prior_" + before]["sha256"] == meta["sha256"]
            if stage == "new":
                assert meta["report"] in proof["source"]
    receipt = {
        k: v
        for k, v in proof.items()
        if k
        in {
            "case",
            "width",
            "period",
            "id",
            "media",
            "boxes",
            "read_only",
            "errors",
            "overflow",
            "small_targets",
            "entry",
            "browser",
            "records",
            "held",
            "all_week",
            "set_count",
            "fallback_origins",
            "totals",
            "source",
            "areas",
            "first_group",
            "rechecked_after_month",
            "landing",
            "download",
            "reopen",
            "refresh",
            "prior_week",
            "prior_month",
        }
    }
    for k, filename in [("download", "download"), ("reopen", "reopened"), ("refresh", "refresh")]:
        if k in proof:
            digest = sha256((source / (filename + ".md")).read_bytes()).hexdigest()
            assert digest == proof[k]["sha256"] == proof["download"]["sha256"]
    receipt["dialogs"] = []
    ids = set()
    for item in proof["dialogs"]:
        assert item["return_movement"] == 0
        assert all(raw[k]["revision"] == rev for k, rev in item["refs"])
        ids.update(k for k, _ in item["refs"])
        event = dict(item)
        if (
            item["name"] not in {"action", "last", "aligned-facts", "limit0", "total4", "final-set"}
            or int(width) != 390
        ):
            del event["text"]
        receipt["dialogs"].append(event)
    table = source / "set-table.json"
    if table.exists() and stage == "new":
        rows = json.loads(table.read_text())
        for ref, revision, _ in rows:
            assert raw[ref]["revision"] == revision
            ids.add(ref)
        receipt["table_ids"] = [ref for ref, _, _ in rows]
    if "fallback" in flags and stage == "new":
        assert proof["fallback_origins"] == len(raw)
        ids.update(raw)
    receipt["screens"] = []
    for filename in selected(stage, case, period, int(width), flags):
        rel = Path(stage) / path / filename
        target = HERE / rel
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source / filename, target)
        receipt["screens"].append(str(rel))
    return receipt, {k: raw[k] for k in sorted(ids)}


def collect(home):
    out = {}
    for stage in ("old", "new"):
        stage_raw = {}
        stage_records = {}
        for token in (HERE / "matrix.txt").read_text().splitlines():
            evidence, raw = parse(home, stage, token)
            for ref, row in raw.items():
                assert stage_raw.setdefault(ref, row) == row
            stage_records[token] = evidence
        out[stage] = dict(records=stage_records, raw=stage_raw)
        print(
            stage,
            len(stage_records),
            sum(len(r["dialogs"]) for r in stage_records.values()),
            len(stage_raw),
        )
    (HERE / "receipts.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    collect(Path(sys.argv[1]).resolve())
