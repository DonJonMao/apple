# SourceLibrary / TheoryLibrary / RAG 基线审计

审计日期：2026-12-02。实际库路径为 `.local/knowledge/sources.sqlite3` 与 `.local/knowledge/theories.sqlite3`，生产代码入口位于 `src/healthzip/knowledge/`。本阶段只读核查，未重建索引、未修改 Gold、未改 RRF/候选预算。

- SourceLibrary 和 TheoryLibrary 是独立 SQLite 库，源码有 `store.py`、`rights.py`、`adjudication.py`、`retrieval.py`、`retrieval_evaluation.py` 等边界。来源身份、版本、许可、撤回/更正和 claim span 在数据模型中分开，但 12 份新增 PDF 的逐条 SourceVersion 与组件权利仍需逐项复核。
- 历史评测文件包括 `src/healthzip/knowledge/data/rag_eval_cases.json`、`rag_holdout.json` 及 `artifacts/v15/retrieval/`。历史分母、查询形式、候选范围和发布版本不能与本轮新增材料混用。
- 指标应分别报告 Recall@K、claim coverage、full evidence contract、answerability、correct abstention、retrieval failure、applicability failure、permission failure。开发回放不是新的独立质量评测。
- M12 只能作为 Outcome Domain 候选证据，不能进入肌肥大、direct/indirect、个人 1RM/kg 或恢复因果候选权限。M11 与 M12 维持独立 DOI/Source。
- 12 份 PDF 的正式许可和补充材料尚有 unresolved/missing 项，故不批准新增生产检索用途。

## Read-only store snapshot

The actual `.local/knowledge/sources.sqlite3` was opened with URI `mode=ro` and `PRAGMA query_only=ON`. At audit time it contained 19 tables, including 158 `source` rows, 405 `version` rows, 409,389 `span` rows, 405,901 `retrieval_unit` rows, 45,310 `retrieval_vector` rows, 1,026 `metric_retrieval_audit` rows, and 30 `chapter_coverage` rows. The actual `.local/knowledge/theories.sqlite3` was read the same way and contained 20 `theory`, 127 `source_claim`, 97 `application_rule`, and 470 `knowledge_evidence_edge` rows. These counts are an audit snapshot only and do not grant claim or production authority. No migration, review update, release update, re-embedding, or write was performed.
