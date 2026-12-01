"""Old full references remain lazy without changing their signed prose."""
import json
from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import (
    LEGACY_FORMAT,
    audit_bundle,
    read_multi_period,
    read_object,
    read_question,
    read_series_directory,
    reconstruct_report,
    save_object,
)
from healthzip.workflows.reports import current_report_source_status
from tests.report_catalog_fixture import make_catalog


def legacy_report(path, *, claim_refs=True):
    fields = make_catalog(path)
    with closing(Repository(path)) as repo:
        fresh = create_report(repo, {key: fields[key] for key in ("cutoff_time", "timezone")},
            period="week", display_count=3, knowledge_root=path.parent / "missing")
        manifest = json.loads(repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=?", (fresh["report_id"],))[0])
        content = read_object(repo, {"$frozen_object": manifest["content_ref"]})
        if not claim_refs:
            content.pop("current_claim_refs", None)
            question = {"id": "W1", "title": "原力量依据", "observation": "原文中 30 kg、10 次；不确定性保留。",
                "report_status": "available", "rows": [{"large_original": "large" * 1000}],
                "evidence": {"applicability_context": {"population": "trained_adults"},
                    "items": [{"claim_id": "original-claim", "version": "original-version",
                        "statement": "这份完整问题只能按需读取。", "required_claim_refs": [{"claim_id": "premise", "version": "1"}]}],
                    "restricted_items": [{"claim_id": "original-restriction", "version": "1"}],
                    "claim_reviews": [{"claim_id": "original-review", "version": "1"}]}}
            content["questions"] = [save_object(repo, "report-question", question)]
            manifest["content_ref"] = save_object(repo, LEGACY_FORMAT, content)["$frozen_object"]
        manifest.pop("reading_ref")
        manifest["storage_format"] = LEGACY_FORMAT
        manifest["version"] = "old-full-references-version"
        manifest["report_id"] = "old-full" if claim_refs else "old-without-claim-index"
        body = "# 原历史报告\n\n## 本期主要发现\n\n原冻结 30 kg、10 次，DOI 10.1000/182。\n\n## 力量训练怎样变化\n\n原事实不改写。\n"
        stored = json.dumps(manifest, ensure_ascii=False)
        repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)", (manifest["report_id"], "local", "2026-11-22", stored, body))
        repo.conn.commit()
    return manifest["report_id"], stored, body


@pytest.mark.parametrize("claim_refs", [True, False])
def test_old_reference_open_and_refresh_skip_original_multi_questions_and_analysis(tmp_path, monkeypatch, claim_refs):
    from healthzip.workflows import report_objects

    path = tmp_path / "old.sqlite3"
    identity, stored, body = legacy_report(path, claim_refs=claim_refs)
    actual = report_objects.read_object
    reads = []
    def counted(repo, reference, **kwargs):
        reads.append(repo.one("SELECT kind FROM report_content_object WHERE object_id=?", (reference["$frozen_object"],))[0])
        return actual(repo, reference, **kwargs)
    monkeypatch.setattr(report_objects, "read_object", counted)
    with closing(Repository(path)) as repo:
        queries = []
        repo.conn.set_trace_callback(queries.append)
        loaded = load_report(repo, identity)
        repo.conn.set_trace_callback(None)
        assert "current" not in loaded
        assert "report-multi-period" not in reads and "report-question" not in reads
        assert not any("FROM analysis_run" in query for query in queries)
        assert loaded["version"] == "old-full-references-version"
        assert loaded["markdown"].encode() == body.encode()
        script = ("from healthzip.db.repository import Repository\n"
            "from healthzip.workflows.period_report import load_report\n"
            "from healthzip.ui.review_page import _render_readable_report\n"
            f"repo=Repository({str(path)!r})\n"
            f"report=load_report(repo,{identity!r})\n"
            "_render_readable_report(report,'old-lazy',repo=repo)\nrepo.close()")
        app = AppTest.from_string(script).run(timeout=60)
        app.run(timeout=60)
        assert not app.exception
        assert "report-multi-period" not in reads and "report-question" not in reads
        assert "全部轨迹" in app.radio(key="multi_period_scope:old-lazy").options
        directory = read_series_directory(repo, loaded)
        assert len(directory["entries"]) == 34
        assert read_multi_period(repo, loaded)["raw_training_records"]
        full = load_report(repo, identity, include_details=True)
        assert reconstruct_report(audit_bundle(repo, identity)) == full
        assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (identity,))) == (stored, body)
        if not claim_refs:
            preview = loaded["questions"][0]
            assert preview["title"] == "原力量依据"
            assert "rows" not in preview and "statement" not in json.dumps(preview)
            status = current_report_source_status(loaded, knowledge_root=tmp_path / "absent")
            assert status["status"] == "unavailable"  # existing historical claims were not silently dropped
            original = read_question(repo, preview)
            assert original["evidence"]["items"][0]["statement"] == "这份完整问题只能按需读取。"
            assert original["rows"]
