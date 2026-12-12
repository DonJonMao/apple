"""Offline cross-check of saved outputs. No application imports or databases required."""
import json
from hashlib import sha256
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((root / name).read_text())


def digest(name):
    return sha256((root / name).read_bytes()).hexdigest()


def same_text(name, text):
    assert text in (root / name).read_text(), (name, text)


def check_page(folder, receipt, name, new):
    page = receipt[name]
    geometry = page["geometry"]
    assert geometry["overflow"] <= 1
    path = folder / (name + ".md")
    assert digest(path) == page["download"]["sha256"] and page["download"]["frozen_exact"]
    if new:
        for label in ("finding", "body", "action", "safety", "update"):
            box = geometry["boxes"][label]
            same_text(path, box["text"])
            if label != "update":
                assert box["visible"] and box["font_px"] >= 16 and box["bottom"] <= geometry["height"]
    return page["id"]


stats = {}
source = read("source.json")
assert source["patch_sha256"] == digest("healthzip-4.17-to-4.18.patch")
assert source["base_patch_sha256"] == digest("healthzip-39379cd-to-4.17.patch")
stats["code_files"] = len(source["files"])
full = read("tests/full-04/summary.json")
assert full["all_passed"] and full["verification_ok"] and full["code_unchanged"]
assert full["coverage"]["exact_identity_match"]
assert full["outcome_counts"] == {"passed": full["coverage"]["executed_count"]}
stats["pytest"] = full["outcome_counts"]
service = {}
for version in ("before", "after"):
    reports = list((root / "reports" / version).glob("*.md"))
    assert len(reports) == 18
    for report in reports:
        item = read(report.with_suffix(".json"))
        assert item["synthetic"] and not item["model_calls"] and item["reopened_equal"]
        assert item["sha256"] == digest(report)
        if version == "after":
            assert item["view"] == "report-reading-view-6"
            s = item["summary"]
            assert s["version"] == "observation-reading-4"
            service[report.stem] = s
            for text in s["brief"].values():
                same_text(report, text)
            records = {p["id"]: p for p in s["records"]}
            assert len(records) == len(s["records"])
            for evidence in s["evidence"]:
                for ref in evidence["refs"]:
                    point = records[ref]
                    same_text(report, f"原组 {ref} · 修订 {point['revision']}")
            if s["period"] == "week":
                assert not any(w in str(s["brief"]) for w in ("本月", "返回月报", "月初"))
        elif report.stem.startswith("W"):
            assert not item["summary"] and item["view"] == "report-reading-view-4"
    cache = read(f"reports/{version}/cache.json")
    assert len(cache) == 5
    answers = [k for k, x in cache.items() if x["same"]]
    assert set(answers) == ({"copy"} if version == "before" else set(cache))
    if version == "after":
        for k, v in cache.items():
            assert v["hot"] == v["cold"]
            assert v["refused"] == ("" if k == "copy" else "preceding_fact_report_snapshot_mismatch")
    stats[f"{version}_cache_matches"] = answers
    stats[f"{version}_original_downloads"] = len(reports)
for key, median in (("W01", 12), ("W02", 11)):
    item = service[key]
    assert item["coverage"] == dict(sessions=1, recorded_work_sets=3, distinct_main_sleep_nights=1)
    assert "各少 2 次" in item["brief"]["finding"]
    assert "10→8" in item["brief"]["finding"]
    same_text(f"reports/after/{key}.md", f"同期中位数相差 {median - 8} 次")
    first = next(e for e in item["evidence"] if e["role"] == "body")
    assert [next(p["date"] for p in item["records"] if p["id"] == i) for i in first["refs"]] == ["2026-11-21", "2026-11-25"]
assert len({service[k]["brief"]["finding"] for k in ("W01", "W02", "W11", "W12", "flat")}) == 1
for key, phrase in (("W03", "较上周同期高"), ("W04", "分化"), ("W05", "移到绳索夹胸之后"), ("W06", "背阔肌"),
                    ("W07", "仍待观察"), ("W08", "仍待观察"), ("W09", "尚无工作组"), ("W10", "先作起点"),
                    ("W11", "68→70 bpm"), ("W12", "先记一项"), ("flat", "60→60 bpm"), ("load", "不跨条件"),
                    ("M01", "2 项先升后回落，1 项持平"), ("M04", "分化"), ("M06", "顺序已变")):
    assert phrase in str(service[key]["brief"])
stats["weeks"] = {}
for version in ("before", "after"):
    new = version == "after"
    folders = sorted((root / "browser/week" / version).glob("*/receipt.json"))
    assert len(folders) == (36 if new else 34)
    durations = []
    for f in folders:
        folder, receipt = f.parent, read(f)
        assert receipt["synthetic"]
        assert receipt["read_only_ledger"]["joint_period_report"] == 1
        identity = check_page(folder, receipt, "history", new)
        width = receipt["history"]["geometry"]["width"]
        if "failure" in receipt:
            fail = receipt["failure"]
            assert identity == fail["id"]
            assert digest(folder / f"{width}-pending.md") == digest(folder / f"{width}-failed.md") == digest(folder / "history.md")
            continue
        assert check_page(folder, receipt, "generated", new) == identity
        assert digest(folder / "generated.md") == digest(folder / "history.md")
        if width == 390 and new:
            assert all(r["width"] == 320 and r["overflow"] <= 1 for r in receipt["scale"].values())
        durations.append(receipt["to_fact_seconds"])
        if receipt["case"] == "W02":
            count = int(folder.name.split("-")[-1])
            assert receipt["restart"] == receipt["task_open"] == (new or count == 8)
            if new:
                assert not receipt["last_week_leaked"]
                assert all(receipt["rejected_" + key] for key in ("report_plan", "report_count", "week_start"))
                assert receipt["links"]["body"]["initial"][0] == "2026-11-25"
                assert receipt["links"]["body"]["other"][0] == "2026-11-21"
                assert receipt["links"]["action"]["initial"][0] == "2026-11-25"
            if count == 8 and width == 390:
                assert receipt["last_week_leaked"] != new
                stats[version + "_mobile"] = {
                    "entry_y": receipt["entry"]["controls"][0]["y"],
                    **{stage + "_action_heading_y": next(b["y"] for b in receipt[stage]["geometry"]["controls"]
                                                         if b["name"] in {"下期关注", "下一步"})
                       for stage in ("generated", "history")}}
    stats["weeks"][version] = dict(browser_runs=len(folders), button_to_fact_s=[min(durations), max(durations)])
    for case in ("M01", "M04", "M06"):
        folder = root / "browser/month" / version / case
        views = read(folder / "receipt.json")["views"]
        assert {v["width"] for v in views} == {390, 1440}
        for v in views:
            assert not v["errors"] and not v["model_attempts"]
            assert v["generated"]["id"] == v["history"]["id"]
            for field, suffix in (("generated", "generated-download"), ("history", "download")):
                assert digest(folder / f"{v['width']}-{suffix}.md") == v[field]["download"]["sha256"]
                assert all(box["visible"] for box in v[field]["geometry"]["boxes"].values())
    hashes = [digest(f"training/{version}/{c}/review-390.png") for c in ("rise", "fall", "same")]
    assert len(set(hashes)) == (3 if new else 1)
    stats[version + "_training_digests"] = hashes
for case, phrase in (("rise", "3 项动作都提高"), ("fall", "3 项动作都回落"), ("same", "持平"), ("mixed", "分化"),
                     ("follow", "8→10"), ("pain", "左胸"), ("ordinary", "尚未确认执行条件一致")):
    same_text(f"training/after/{case}/reading.txt", phrase)
assert read("daily/service/receipt.json")["checks_passed"]
history = read("compat/results/receipt.json")
assert history["all_downloads_exact"] and history["all_frozen_objects_unchanged"] and not history["browser_model_attempts"]
stats["compat_service_reopens"] = history["service_reopens_after"]
stats["compat_downloads"] = history["browser_downloads"]
for name in ("public", "synthetic"):
    matrix = read(f"model/{name}/summary.json")
    assert not any(matrix[k] for k in ("real_model_matrix_verified", "new_real_model_calls", "new_real_budget_reservations", "outbound_socket_attempts"))
    assert matrix["ledger_before_sha256"] == matrix["ledger_after_sha256"] == "37d0e09c79c2f534759376601ff89d21cb2960236d774618eb73e33ae63daaca"
    assert len(matrix["results"]) == 18 and all(r["schema_passed"] and r["publication_valid"] and r["reopened_headline_exact"] for r in matrix["results"])
    stats["controlled_" + name] = len(matrix["results"])
for period in ("week", "month"):
    for width in (390, 1440):
        path = root / f"model/browser-{period}/{width}"
        r = read(path / "receipt.json")
        assert r["completed"] and r["publication_valid"] and r["same_headline_reopened"]
        assert r["fact_id"] == r["preceding_id"] != r["final_id"] and r["input_snapshot"] == r["final_snapshot"]
        assert not (r["outbound_socket_attempts"] or r["new_real_model_calls"] or r["repairs"])
        for name in ("facts", "explained"):
            assert digest(path / f"{name}.md") == digest(path / f"{name}-history.md")
        stats[f"controlled_{period}_{width}"] = {key: r[key] for key in ("fact_visible_seconds", "explanation_readable_seconds", "after_gate_until_readable_seconds")}
scale = read("scale/summary.json")
assert len(scale) == 4 and all(x["read_only"] and x["browser_pass"] and x["browser_first_reopen_s"] <= 3 and x["browser_hot_reopen_p95_s"] <= 1 for x in scale)
stats["scale_downloads"] = sum(x["downloads_verified"] for x in scale)
monthly = read("monthly-regression/summary.json")
assert monthly["reports"] == 42 and monthly["rows_checked"] == 481 and len(monthly["cross_status"]) == 12
stats["real_model_matrix_verified"] = False
stats["new_real_model_calls"] = 0
print(json.dumps(stats, ensure_ascii=False, indent=2))
