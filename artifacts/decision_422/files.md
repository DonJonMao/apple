# 4.22 文件清单

基线 `934172a2fbc823f871e1e8847df6f011044d82b1`。只在临时副本应用补丁后逐一核对内容，再反向应用并核对基线。

[补丁](healthzip-4.22.patch) · [完整 SHA-256](checks/files.json)

| 文件 | 操作 | SHA-256 前 16 位 |
|---|---|---|
| `.streamlit/config.toml` | 修改 | `cdadfbbd92f8a269` |
| `README.md` | 修改 | `e7f10c3f7f4ba9ea` |
| `app.py` | 修改 | `ff1ba8bf5a183359` |
| `docs/training_decision_422.md` | 新增 | `007867ea43e929bd` |
| `src/healthzip/ai/muscle_judgment.py` | 修改 | `0551d46f8f6095dd` |
| `src/healthzip/ai/muscle_selection.py` | 修改 | `b126b5d8bf232b0f` |
| `src/healthzip/analytics/muscle_judgment.py` | 修改 | `0a6de8b889ec9320` |
| `src/healthzip/analytics/report_observations.py` | 修改 | `d5ccc0d4a7e441f9` |
| `src/healthzip/training/current.py` | 修改 | `8f689c148e14c8d1` |
| `src/healthzip/training/daily_decisions.py` | 修改 | `dea5cb8c2865b437` |
| `src/healthzip/training/daily_history.py` | 修改 | `57c65cff9b830482` |
| `src/healthzip/training/option_scope.py` | 新增 | `96abcfc2d26dbc0d` |
| `src/healthzip/training/review_option.py` | 修改 | `fd82bca872aa2e41` |
| `src/healthzip/training/session_review.py` | 修改 | `66534789ae7257b2` |
| `src/healthzip/training/session_review_facts.py` | 修改 | `e8038a812cad99a0` |
| `src/healthzip/training/session_review_reading.py` | 修改 | `e8db1f4a4c940dfd` |
| `src/healthzip/training/state_scope.py` | 修改 | `2bb520116b222336` |
| `src/healthzip/ui/assets/glass.css` | 新增 | `2d05c26f1c3efa30` |
| `src/healthzip/ui/assets/report_graph.css` | 新增 | `3169d35acf19ca70` |
| `src/healthzip/ui/current_training.py` | 修改 | `320f6da934442d80` |
| `src/healthzip/ui/muscle_judgment.py` | 修改 | `056073903edca823` |
| `src/healthzip/ui/report_graph.js` | 新增 | `6e6ee1269d68b9ee` |
| `src/healthzip/ui/report_graph.py` | 新增 | `b02ccc0c09141de9` |
| `src/healthzip/ui/report_observations.py` | 修改 | `6f90b4caf736b16d` |
| `src/healthzip/ui/review_page.py` | 修改 | `c93c4de8865428f1` |
| `src/healthzip/ui/strength_component/index.html` | 修改 | `999f2de609543fa8` |
| `src/healthzip/ui/strength_component/workbench.css` | 修改 | `42673a8f27f9ce87` |
| `src/healthzip/ui/strength_component/workbench.js` | 修改 | `b6c949e18ff3ea8d` |
| `src/healthzip/ui/theme.py` | 修改 | `e090d426bc57301e` |
| `src/healthzip/ui/training_bridge.py` | 修改 | `560cd41b5e188ec1` |
| `src/healthzip/ui/training_workbench.py` | 修改 | `4bacb86e4bbfe021` |
| `src/healthzip/workflows/multi_period.py` | 修改 | `cfcc3311ecbb9212` |
| `src/healthzip/workflows/muscle_judgment.py` | 修改 | `ff68d128e14445dc` |
| `src/healthzip/workflows/muscle_judgment_reading.py` | 修改 | `85b227d2b5b6c57d` |
| `src/healthzip/workflows/observation_execution.py` | 新增 | `54ff81aee946c84b` |
| `src/healthzip/workflows/observation_followup.py` | 修改 | `6d6ff7a7623ed24c` |
| `src/healthzip/workflows/observation_handoff.py` | 修改 | `369900d7bc8d5d3d` |
| `src/healthzip/workflows/observation_prose.py` | 修改 | `d0b4f7b199d2d8e9` |
| `src/healthzip/workflows/period_report.py` | 修改 | `dbe585aaca75d3e4` |
| `src/healthzip/workflows/report_catalog.py` | 修改 | `5d253df65de296a0` |
| `src/healthzip/workflows/report_graph.py` | 新增 | `92d90806f3172e8c` |
| `src/healthzip/workflows/report_objects.py` | 修改 | `20c6caec0deea0d3` |
| `src/healthzip/workflows/report_reading.py` | 修改 | `62882c2e60a7591e` |
| `src/healthzip/workflows/weekly_reading.py` | 修改 | `1e1cd0f8b4804ce9` |
| `tests/integration/test_f1f4_target_coverage.py` | 修改 | `962fd8ded90c06d1` |
| `tests/integration/test_observation_history_422.py` | 新增 | `33652231677c2eed` |
| `tests/integration/test_option_scope_422.py` | 新增 | `316612effe7c1ece` |
| `tests/integration/test_pretraining_422.py` | 新增 | `4f0862828ee8ccef` |
| `tests/integration/test_report_daily_reading_projection.py` | 修改 | `17dca48fbc6d7326` |
| `tests/integration/test_report_generation_settings.py` | 修改 | `84ddd773ee2eeaa8` |
| `tests/integration/test_report_graphs_422.py` | 新增 | `17d3b1309966d737` |
| `tests/integration/test_training_bridge.py` | 修改 | `2f88120c8f102016` |
| `tests/training/flow_420_browser.py` | 修改 | `1b92d15cf1021563` |
| `tests/training/flow_421_browser.py` | 修改 | `2e75004449860e30` |
| `tests/training/flow_422_browser.py` | 新增 | `c0b6e7fde794e9b2` |
| `tests/training/pretraining_cases_browser_419.py` | 修改 | `97909d74adb798ec` |
| `tests/training/pretraining_explanation_browser.py` | 修改 | `796e6d0799798019` |
| `tests/training/record_navigation_browser.py` | 修改 | `c0db83251ef34454` |
| `tests/training/training_reader_browser.py` | 修改 | `4ccc58948f0ab54d` |
| `tests/unit/test_muscle_judgment_model.py` | 修改 | `5690c4ed7a5a689c` |
| `tools/decision_compat_419.py` | 修改 | `fafa892dd7c6f8c9` |
| `tools/decision_replay_419.py` | 修改 | `a2ec8912d9b8bbd5` |
| `tools/monthly_reader_browser.py` | 修改 | `30f1bebcd2f9c3b3` |

验收工件在同级目录，独立于补丁。原有未跟踪文件和删除项未纳入。
