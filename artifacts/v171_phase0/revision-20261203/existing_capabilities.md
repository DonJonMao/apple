# Existing capability matrix

审计日期：2026-12-02。

|能力|代码证据|状态|已核实|限制/缺口|
|---|---|---|---|---|
|Apple Health ZIP import|`src/healthzip/importers/apple_zip.py, apple_xml.py`|implemented_and_tested|streamed XML, ZIP safety, synthetic fixtures|real export not in repo|
|body record revisions|`db/repository.py, temporal schema`|implemented_and_tested|source revisions and temporal visibility|scope-specific acceptance remains|
|77 MetricResult|`science/metrics.json, engine.py`|implemented_not_fully_validated|registered metric schema and engine|per-metric evidence/claim status requires separate audit|
|two observation extensions|`analytics/alternate_observations.py, v15 docs`|implemented_not_fully_validated|observation contracts exist|not all source claims/applicability independently reviewed|
|exercise catalog|`training/exercise_catalog_seed.json`|implemented_and_tested|46 seed exercises, versioned definitions|scientific review unapproved|
|exercise conditions/equipment|`training schema/service`|implemented_not_fully_validated|equipment/load/ROM condition fields|unknown conditions remain unknown|
|muscle participation mapping|`training/anatomy.py`|schema_only|proposal/reviewed snapshot distinction|0 approved mappings|
|action-level history|`training/current.py, daily_history.py`|implemented_and_tested|single-action history and issuance freeze|not muscle-level synthesis|
|set-level advice|`training/daily_decisions.py`|implemented_not_fully_validated|optional set trial decisions|not session-level|
|sleep-strength relation|`analytics/sleep_strength.py`|implemented_not_fully_validated|descriptive paired observations|no individual causal claim|
|RHR/SDNN observations|`analytics/health_context.py`|implemented_not_fully_validated|joint observation context|measurement/applicability limits|
|body/training timeline|`workflows/multi_period.py`|implemented_not_fully_validated|period facts and frozen reports|cross-domain causal inference prohibited|
|multi-period performance|`workflows/multi_period.py, longitudinal.py`|implemented_not_fully_validated|per-action trajectories|no approved multi-action muscle aggregate|
|weekly/monthly reports|`workflows/period_report.py`|implemented_and_tested|frozen daily/weekly/monthly structures|summary caps and UI limits|
|full trajectory reading|`workflows/report_reading.py, review_page.py`|implemented_not_fully_validated|audit bundle and paged detail|history list and compact caps|
|SourceLibrary|`knowledge/store.py, sources.sqlite3`|implemented_not_fully_validated|separate source DB and rights model|new PDF identity/rights cross-check pending|
|TheoryLibrary|`knowledge/store.py, theories.sqlite3`|implemented_not_fully_validated|separate theory DB and claim spans|new claims not promoted|
|evidence retrieval|`knowledge/retrieval.py, metric_retrieval.py`|implemented_not_fully_validated|lexical/hybrid routes and eval fixtures|historical denominators must remain fixed|
|application rules|`knowledge/applicability.py, product.py`|implemented_not_fully_validated|authority and applicability filters|Outcome Domain bindings incomplete|
|scientific review|`knowledge/adjudication.py`|partially_implemented|review workflow and statuses|professional review not established for this phase|
|license management|`knowledge/rights.py`|implemented_not_fully_validated|license metadata and gates|several local PDF rights unresolved|
|permissions/refusal|`knowledge/quality.py, rights.py`|implemented_and_tested|permission-first refusal paths|new material authorization pending|

状态枚举按 Phase 0 文档使用。生产实现、数据库和历史报告未修改。
