"""The ordinary reader defers its full frozen appendix until explicitly read."""
import hashlib

from streamlit.testing.v1 import AppTest


def test_long_appendix_is_explicit_and_scoped_to_the_selected_report():
    appendix = "\n\n## 合成冻结证据\n\n" + ("逐组原值保留；没有删减记录。\n\n" * 12000) + "证据末尾原文。\n"
    markdown = "本月冻结摘要。\n<details><summary>完整证据、逐组记录与计算口径</summary>" + appendix + "</details>"
    digest = hashlib.sha256(markdown.encode()).hexdigest()
    script = f'''import hashlib
import streamlit as st
from healthzip.ui.report_observations import render_observation_report
markdown = {markdown!r}
identity = st.radio("合成冻结报告", ["first", "second"], key="chosen_report")
report = {{"report_id": identity, "report_month": "2026-11", "markdown": markdown,
           "reading_view": {{"version": "report-reading-view-4"}}}}
summary = {{"window": {{"start": "2026-11-01", "timezone": "Asia/Shanghai"}},
    "last_training_date": "2026-11-25", "targets": [{{"label": "合成目标", "findings": ["可读的冻结实绩。"],
        "limitation": "合成界面验证。"}}], "coverage": {{"sessions": 1, "recorded_work_sets": 1}},
    "body": [], "actions": [], "records": []}}
render_observation_report(None, report, summary, "completed:" + identity)
st.download_button("下载冻结原文", markdown, file_name="synthetic.md", on_click="ignore")
st.session_state["original_markdown_sha256"] = hashlib.sha256(markdown.encode()).hexdigest()
'''
    app = AppTest.from_string(script, default_timeout=30).run()
    assert not app.exception
    assert any("可读的冻结实绩" in item.value for item in app.markdown)
    assert all("合成冻结证据" not in item.value for item in app.markdown)
    assert app.session_state["original_markdown_sha256"] == digest
    assert len(app.get("download_button")) == 1

    app.button(key="completed:first:read_full_evidence").click().run()
    assert not app.exception
    assert any(item.value.strip() == appendix.strip() for item in app.markdown)
    assert app.session_state["original_markdown_sha256"] == digest
    app.run()
    assert any(item.value.strip() == appendix.strip() for item in app.markdown)

    app.radio(key="chosen_report").set_value("second").run()
    assert not app.exception
    assert all("合成冻结证据" not in item.value for item in app.markdown)
    assert app.session_state["original_markdown_sha256"] == digest
    assert len(app.get("download_button")) == 1
