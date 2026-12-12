# 4.20 文件清单

基线 `355e8f2f83738563b36279895a7133a9a7c84bf1`。只在临时副本应用补丁后逐一核对内容，再反向应用并核对基线。

[补丁](healthzip-4.20.patch) · [完整 SHA-256](checks/files.json)

| 文件 | 操作 | SHA-256 前 16 位 |
|---|---|---|
| `README.md` | 修改 | `7d8feaa0ac6384b9` |
| `docs/training_decision_420.md` | 新增 | `8b56044727756ea7` |
| `src/healthzip/analytics/muscle_judgment.py` | 修改 | `3d2e343b14924209` |
| `src/healthzip/analytics/report_observations.py` | 修改 | `9c587c9e85bc2217` |
| `src/healthzip/training/plan_comparison.py` | 新增 | `7b0bf52592e3ce7b` |
| `src/healthzip/training/review_binding.py` | 修改 | `ca3e8fc96d58dd32` |
| `src/healthzip/training/session_review.py` | 修改 | `5fb8d2a2167024e4` |
| `src/healthzip/training/session_review_facts.py` | 修改 | `5a3132c6f83081b8` |
| `src/healthzip/training/session_review_reading.py` | 修改 | `6ba1e0ce44d6ce8d` |
| `src/healthzip/ui/strength_component/workbench.js` | 修改 | `034648121e07f60b` |
| `src/healthzip/workflows/longitudinal.py` | 修改 | `4beb1115cfb7b0c5` |
| `src/healthzip/workflows/multi_period.py` | 修改 | `4fb95bc8c4951167` |
| `src/healthzip/workflows/muscle_judgment.py` | 修改 | `3b0326cd129cee0a` |
| `src/healthzip/workflows/period_report.py` | 修改 | `9b6ed49cc681e164` |
| `src/healthzip/workflows/report_catalog.py` | 修改 | `7b2862602e813de3` |
| `src/healthzip/workflows/report_objects.py` | 修改 | `00f085f8a0ef0ef8` |
| `src/healthzip/workflows/report_reading.py` | 修改 | `6d751a4126eb053e` |
| `src/healthzip/workflows/weekly_reading.py` | 修改 | `261225d08a6dbc8b` |
| `tests/integration/test_f1f4_target_coverage.py` | 修改 | `a1b74fd3542acd7d` |
| `tests/integration/test_pretraining_reading_419.py` | 修改 | `2b68e08f9d0ce1e0` |
| `tests/integration/test_pretraining_sleep_420.py` | 新增 | `58673c27959c136c` |
| `tests/integration/test_report_daily_reading_projection.py` | 修改 | `c19a47ea724cc32b` |
| `tests/integration/test_training_decision_420.py` | 新增 | `6acfbc18c6c9b192` |
| `tests/integration/test_weekly_420.py` | 新增 | `cd3850f3523206d1` |
| `tests/training/flow_420_browser.py` | 新增 | `6ce50babf93d5df4` |
| `tests/training/strength_picker_events_check.cjs` | 修改 | `908ff43ddba570cc` |
| `tools/monthly_reader_browser.py` | 修改 | `61838b93d1c6cda5` |

验收工件在同级目录，独立于补丁。原有未跟踪文件和删除项未纳入。
