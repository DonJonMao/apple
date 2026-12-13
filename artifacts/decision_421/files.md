# 4.21 文件清单

基线 `fe4825816a46fd01ffdaa643094e34c6ca04ae98`。只在临时副本应用补丁后逐一核对内容，再反向应用并核对基线。

[补丁](healthzip-4.21.patch) · [完整 SHA-256](checks/files.json)

| 文件 | 操作 | SHA-256 前 16 位 |
|---|---|---|
| `README.md` | 修改 | `d941292a42d9fda3` |
| `docs/training_decision_421.md` | 新增 | `3cb02987a53bb7fb` |
| `src/healthzip/analytics/muscle_judgment.py` | 修改 | `9d4d4556d68180fe` |
| `src/healthzip/analytics/report_observations.py` | 修改 | `a2c334dca08b91f6` |
| `src/healthzip/training/plan_comparison.py` | 修改 | `c511c91fab1cf33c` |
| `src/healthzip/training/review_option.py` | 修改 | `215acf6c76d970b1` |
| `src/healthzip/training/session_review.py` | 修改 | `70e11a7140c845f9` |
| `src/healthzip/training/session_review_facts.py` | 修改 | `a702d0b5c543a167` |
| `src/healthzip/training/session_review_reading.py` | 修改 | `9f4c9243a7ab9446` |
| `src/healthzip/ui/strength_component/workbench.js` | 修改 | `a77797a25001d683` |
| `src/healthzip/workflows/multi_period.py` | 修改 | `f2f3caacdfa10776` |
| `src/healthzip/workflows/muscle_judgment.py` | 修改 | `a004595dd6e7e875` |
| `src/healthzip/workflows/observation_followup.py` | 修改 | `56aebedd99247905` |
| `src/healthzip/workflows/observation_handoff.py` | 新增 | `ae330780d242472f` |
| `src/healthzip/workflows/observation_prose.py` | 修改 | `5d10f161992ab7b7` |
| `src/healthzip/workflows/period_report.py` | 修改 | `b9aaf861640d5bd1` |
| `src/healthzip/workflows/report_catalog.py` | 修改 | `9e5a735fa8d4deac` |
| `src/healthzip/workflows/report_objects.py` | 修改 | `86adee93bff3669f` |
| `src/healthzip/workflows/report_reading.py` | 修改 | `7a2827206362b62c` |
| `src/healthzip/workflows/weekly_reading.py` | 修改 | `837a1e83ebb30cdc` |
| `tests/decision_fixture_421.py` | 新增 | `5b1d1c629a319735` |
| `tests/integration/test_f1f4_target_coverage.py` | 修改 | `bec9404b638f44aa` |
| `tests/integration/test_monthly_reading_revision.py` | 修改 | `c13bc3e428823e87` |
| `tests/integration/test_report_daily_reading_projection.py` | 修改 | `86ec4716afec8af5` |
| `tests/integration/test_reports_421.py` | 新增 | `9ad4b9464a584172` |
| `tests/integration/test_review_options_421.py` | 新增 | `e9099071c9aff37c` |
| `tests/integration/test_training_decision_420.py` | 修改 | `2110fa649cc86e39` |
| `tests/integration/test_training_decision_421.py` | 新增 | `ab6fc0d656e7fb52` |
| `tests/integration/test_weekly_419.py` | 修改 | `f979674c097b3507` |
| `tests/integration/test_weekly_counterexamples.py` | 修改 | `da8d2c9c1011c6db` |
| `tests/report_fixture_421.py` | 新增 | `8f8f2fc0df4e1d1c` |
| `tests/training/flow_421_browser.py` | 新增 | `94ce288ee9d70deb` |
| `tests/training/strength_calendar_keys_check.cjs` | 修改 | `9ca5a757959de743` |
| `tests/training/strength_picker_events_check.cjs` | 修改 | `13f56e42cd8fff08` |
| `tools/decision_replay_421.py` | 新增 | `cfdfb88df68fd751` |
| `tools/monthly_reader_browser.py` | 修改 | `ee72bd943d36bd7e` |

验收工件在同级目录，独立于补丁。原有未跟踪文件和删除项未纳入。
