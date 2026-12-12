"""Read-only audit of the offline package. No product imports or network."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

base = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((base / path).read_text())


def sha(path):
    return hashlib.sha256((base / path).read_bytes()).hexdigest()


def decode(line):
    _, stamp, task, load, value, rir, _ = line.split("|")
    task = re.sub(r"（[^（）]*）(?=／)", "", task)
    if match := re.fullmatch(r"第 ([0-9.]+) 档", load):
        load = "器械刻度" + match[1] + " level"
    return f"|{stamp[:10]}|{task}|{load}|{value}|{rir}|"


def verify():
    out = {"synthetic_only": True, "stages": {}, "case_count": 42, "key_rows_per_stage": 481}
    raw = {}
    for side in ("before", "after"):
        home = Path("reports", side)
        receipt = read(home / "summary.json")
        assert receipt["new_external_model_calls"] == 0
        assert receipt["reports"] == 42 and receipt["rows_checked"] == 481
        rows = read(home / "rows.json")
        assert rows["reports"] == 30 and rows["key_rows"] == 343
        checks = {}
        for batch in ("run1", "bound1", "cross"):
            for key, record in read(home / batch / "receipt.json").items():
                folder = home / batch
                if batch == "run1":
                    folder /= "reports"
                path = folder / (key + ".md")
                assert sha(path) == record["sha256"]
                assert record.get("identical_on_reload", record.get("same_on_reload"))
                content = (base / path).read_text()
                table = content.partition("## 关键记录")[2].partition("<details>")[0]
                lines = [line for line in table.splitlines() if line.startswith("|20")]
                standard = list(map(decode, lines)) if side == "after" else lines
                if batch != "cross":
                    original = rows["cases"][key]
                    assert original["sha256"] == sha(path) and not original["mismatches"]
                    assert original["rows"] == len(lines)
                if batch == "cross":
                    assert Counter(standard) == Counter(record["expected_rows"])
                if side == "before":
                    raw[key] = Counter(standard)
                else:
                    assert raw[key] == Counter(standard), key
                    pairs = re.findall(r"^- (\d+) · (\S+) · 原组 (\S+) · 修订 (\S+) ·", content, re.M)
                    assert len(lines) == len(pairs) == len({r[2] for r in pairs})
                    for i, (n, stamp, ref, revision) in enumerate(pairs, 1):
                        assert int(n) == i and str(revision).isdigit()
                        assert lines[i - 1].split("|")[1] == stamp[:16].replace("T", " ")
                checks[key] = dict(rows=len(lines), sha256=sha(path), path=path.as_posix())
        assert len(checks) == 42 and sum(row["rows"] for row in checks.values()) == 481
        out["stages"][side] = checks
    old, new = [read(f"reports/{s}/summary.json") for s in ("before", "after")]
    assert old["cross_status"] == new["cross_status"] and len(new["cross_status"]) == 12
    assert old["timeline_results"]["same_day_reversal"] == ["completed"]
    assert new["timeline_results"] == {"one_session_per_day_control": ["completed"],
        "same_day_reversal": ["unavailable"], "staggered_exercises": ["completed", "completed"]}
    assert all(v[0] == "completed" for v in old["controlled_results"].values())
    assert {k for k,v in new["controlled_results"].items() if v[0] == "completed"} == {"bench_with_bench_body_control"}
    out["timeline"] = new["timeline_results"]
    out["scope"] = new["controlled_results"]
    for case, row in read("reports/after/timeline.json")["cases"].items():
        for run in row["runs"]:
            assert all(set(p["required_recent"]) <= set(p["allowed_recent"]) for p in run["inputs"])
    for k, stage in (("observed_rise", "before"), ("baseline_ineligible", "after")):
        actions = read("reports/"+stage+"/run1/results/F05.json")["summary"]["actions"]
        act = next(a for a in actions if a.get("baseline_revision_change"))
        assert act["status"] == k
        if stage == "after":
            assert not act.get("followup") and act["restart"]["value"] == 10
            assert act["prior_observation"]["baseline"]["value"] == 8
            assert act["baseline_revision_change"]["current"]["value"] == 6
        else:
            assert [act["followup"][key] for key in ("before", "after")] == [6, 10]
    a = read("reports/after/pretraining.json")[-1]
    assert a["followup"] == [8, 10] and a["plan_status"] == "conditions_changed"
    assert a["plan_targets"][0]["sets"][0]["load_value"] == 65
    assert {e["metric"] for e in a["prepared_body"]} == {"STATE-PAIN", "STATE-FATIGUE"}
    t = read("training/browser-06/receipt.json")["results"]
    assert len(t) == 8
    assert all(not row["errors"] and row["reload_same_review"] and row["issues"] == 1 for row in t)
    pain = next(row for row in t if row["case"] == "changed-plan-pain")
    assert all(phrase in pain["text"] for phrase in ("不适", "不为复测继续", "8→10", "65 kg"))
    original = read("training/browser-before/receipt.json")["results"][0]
    assert original["set_ids"] == pain["set_ids"] and "可沿用原计划" in original["text"]
    assert "可沿用原计划" not in pain["text"]
    out["training_views"] = sum(len(row["widths"]) for row in t)
    for name in ("personal", "targets"):
        timing, service = read(f"browser/reopen-final/{name}.json"), read(f"scale/{name}.json")
        assert timing["passed"] and timing["before"] == timing["after"] and not timing["errors"]
        assert len(timing["reads"]) == 31 and len(service["warm_s"]) == 30
        assert all(not r["model_attempts"] and r["download"]["sha256"] == service["sha"] for r in timing["reads"])
        assert sorted(r["seconds"] for r in timing["reads"][1:])[28] == timing["hot_p95"] <= 1 and timing["cold"] <= 3
        out[name] = {"cold": timing["cold"], "hot_p95": timing["hot_p95"], "reopens": 31}
    batches = read("browser/summary.json")["batches"]
    for stage, expected in (("before",22),("after-verified",28)):
        batch = batches[stage]
        assert batch["count"] == expected == len(batch["views"])
        for view in batch["views"]:
            assert not view["errors"] and view["read_only"]
            home = Path("browser", stage, view["case"])
            suffixes = ["download"]
            if view["downloads"] == 2:
                suffixes.append("generated-download")
            if view["downloads"] == 3:
                suffixes.extend(["pending","failed"])
            assert all(sha(home / f'{view["width"]}-{s}.md') == view["sha256"] for s in suffixes)
            if view.get("default_action"):
                assert view["default_action"]["latest_signed_record"]
            if view["version"] == "observation-reading-3":
                raw_view = next(r for r in read(home / "receipt.json")["views"] if r["width"] == view["width"])
                assert "history" in raw_view and ("generated" in raw_view or "failure" in raw_view)
                for route in ("history", "generated"):
                    if route not in raw_view:
                        continue
                    geometry = raw_view[route]["geometry"]
                    boxes = geometry["boxes"]
                    assert geometry["overflow"] <= 1
                    assert all(boxes[key]["text"] for key in ("finding", "body", "action", "update"))
                    assert boxes["safety"]["text"] or not (base / home / "390-download.md").read_text().split("## 关键记录")[-1].split("<details>")[0].count("|20")
                    assert all(b["visible"] and b["font_px"] >= 16 for b in boxes.values() if b["text"])
        out["browser_"+stage] = batch["totals"]
    for item, data in read("reports/combined/receipt.json").items():
        assert data["sha256"] == sha("reports/combined/" + item + ".md") and data["reopened"]
    assert read("reports/combined/receipt.json")["unpaired_respiration"]["summary_identical_to_aligned"]
    assert not read("model/browser-before/390/receipt.json")["publication_text_matches"][0]["page"]
    for width in ("390","1440"):
        home = Path("model/browser", width)
        row = read(home / "receipt.json")
        assert row["completed"] and row["same_headline_reopened"] and row["publication_valid"]
        assert not row["errors"] and row["in_memory_calls"] == 1 and row["repairs"] == 0
        assert not any(row[k] for k in ("new_real_model_calls","outbound_socket_attempts","new_real_budget_reservations"))
        assert row["fact_id"] == row["preceding_id"] != row["final_id"]
        assert row["input_snapshot"] == row["final_snapshot"]
        assert all(pair["page"] and pair["download"] for pair in row["publication_text_matches"])
        assert sha(home / "facts.md") == sha(home / "facts-history.md") == row["fact_sha256"]
        assert sha(home / "explained.md") == sha(home / "explained-history.md") == row["final_download"]["sha256"]
    out["controlled_ui_widths"] = [390,1440]
    m = read("model/offline7/summary.json")
    assert m["software_checks"] == len(m["results"]) == 18 and m["permutation_pairs_verified"] == 4
    assert not any(m[k] for k in ["real_model_matrix_verified", "new_real_model_calls",
                                "new_real_budget_reservations", "outbound_socket_attempts"])
    assert m["ledger_before_sha256"] == m["ledger_after_sha256"] == read("model/deferred.json")["original_ledger_sha256"]
    for row in m["results"]:
        assert row["publication_valid"] and row["reopened_headline_exact"] and row["schema_passed"] and not row["external_calls"]
        assert sha("model/offline7/"+row["slot"]+"/month.md") == row["markdown_sha256"]
        assert row["reordered"] == (row["case"] in ("M02","M05"))
    out["controlled"] = 18
    out["new_real_model_calls"] = 0
    out["real_model_matrix_verified"] = out["human_reading_verified"] = False
    assert read("model/history-replay/receipt.json")["markdown_sha256"] == sha("model/history-replay/month.md")
    suite = read("tests/full-05/summary.json")
    assert suite["all_passed"] and suite["verification_ok"] and suite["code_unchanged"]
    assert suite["coverage"]["exact_identity_match"] and suite["outcome_counts"] == {"passed":3983}
    out["suite"] = suite["outcome_counts"]
    out["code_sha256"] = suite["source_after_sha256"]
    assert all(read("tests/full-05/source-after.json")["files"][f["path"]] == f["sha256"] for f in read("source.json")["files"])
    return out


if __name__ == "__main__":
    assert __debug__, "Use python without -O"
    print(json.dumps(verify(), ensure_ascii=False, indent=2))
