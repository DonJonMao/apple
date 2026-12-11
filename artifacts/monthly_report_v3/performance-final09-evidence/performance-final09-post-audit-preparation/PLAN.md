# Formal browser09 post-measurement audit preparation

Status: preparation only. No database has been opened and no input/corpus hash has been run by this preparation. No audit result, pass, or latency conclusion exists yet. Root must release this script only after all three formal browser09 processes and their generation/reopen phases have finished, with no measurement or competing experiment running.

Only this new local directory is writable. The script never imports or executes worker04, the browser driver, product modules, tests, harnesses, or model code. In particular worker04 has an unguarded main and must not be imported. Its small preparation JSON supplies an independently retained target-input cross-check.

## Hash identity and historical bridge

The exact old05 typed-row implementation was not recovered. Do not infer it from stored hashes. Use the explicitly new `browser09-schema-typed-row-multiset-1` definition: table_info column schema, per-value type byte plus eight-byte big-endian payload length, UTF-8 text, exact BLOB bytes, decimal integers, IEEE-754 big-endian doubles, and a null tag; SHA-256 each complete row, sort the fixed-size row digests including duplicates, then hash version/schema/row count/digests. No sampling, truncation, table subset substitution, or row-order assumption.

Rehash the three retained **08 workspaces**, both original raw DBs, and all three **09 workspaces** using that same new primitive. This directly bridges 09 to the retained 08 inputs without claiming new hashes equal old05/08 hashes. Preserve the old05 and08 receipts and their old SHA values. Old05/08 covered eight raw tables; the new audit covers nine total, including `source_revision` and the previously unrecorded `training_session_exercise`. All nine are compared directly against08. Additionally reproduce worker04's independent `ORDER BY rowid` compact JSON/`blob_hex` identity for target raw inputs and the original audit prefix; this is a separately named algorithm.

## Read scope

- Cases: personal-month, personal-week, target-scale-month. Resolve each retained root only from that version's completed `summary.json`. Raw DB: `.local/healthzip.sqlite3`; KB: `.local/knowledge/{sources,theories}.sqlite3`. Original personal and target DBs and the shared complete original KB come from the reviewed09 driver plan.
- Raw tables: health_sample, source_revision, strength_session, strength_set, training_event, training_session_exercise, subjective_log, body_measurement, workout. All persisted columns, rows, duplicates and BLOB bytes participate.
- Knowledge: the complete scientific corpus/authority table set recorded by05 and08, including acquisition and authority revision tables. Enumerate non-`sqlite_%` tables and reject an unreviewed extra or missing table. Do not use only `healthzip.knowledge.revisions.TABLES`, which is narrower. Internal SQLite tables and derived indexes are separately identified, not called scientific inputs. `sqlite_sequence` is informational; its metric_retrieval_audit sequence can advance with allowed appends.
- Only `sources.sqlite3.metric_retrieval_audit` may append. Read/hash the full table, verify its first1756 rows in rowid order against the complete original1756-row table and worker04's known prefix identity, and report every08/09 copy's actual rows and addition count separately. Nine appended rows per copy is reported as a checked expectation, never prefilled as an observed result.
- Original raw DB frozen report counts must remain the historical zero. Check all08 and09 saved report IDs, content/reading references, Markdown SHA/bytes and both phase/download records. Restore and compare the complete multi_period, without ignored fields, once for each distinct saved reading text in a new case's stable read transaction; other IDs must have that exact same reading text (not merely an assumed cache hit), which selects the same saved multi reference in the same immutable snapshot. Separately compare every ID's actual Markdown bytes to its case's first08 frozen report. This covers all93 IDs by explicit reference identity and records which IDs actually required a new full graph traversal. It does not claim93 independent graph comparisons or full report/question/evidence/reading/finding-link semantic equivalence. Never-executed v1's redundant traversal of the same graphs and its exact hashes are preserved in pre-release-v1.
- The08 target reference's outer/Markdown/reading identity is additionally pinned to worker04's preparation. Preserve all original03 exported failure evidence by checking its local original SHA and existing public SHA against the historical export receipts. Do not change03 failures into passes or replace any sample.

## Read-only enforcement and outputs

Every DB connection is on an explicit resolved allowlist, URI `mode=ro`, `query_only=ON`, with write/DDL/attach denial. Each file is read in a read transaction, then checked for data_version or inode/size/mtime change. No migration, retrieval, audit insertion, report generation, product reader import, database backup or model call is available. SQL frozen restoration independently follows only saved object references and validates the saved multi-member/part digests. A malformed/unsupported stored format fails.

Before any DB opens, require a reviewed root release JSON with:

```json
{
  "explicit_root_release": true,
  "all_three_formal_browser_cases_finished": true,
  "no_formal_measurement_or_competing_experiment_running": true,
  "audit_script_sha256": "<run.py SHA>",
  "audit_plan_sha256": "<PLAN.md SHA>",
  "formal_orchestration_receipt_sha256": "<completed09 orchestration receipt SHA>"
}
```

The script also requires orchestration status `browser_runs_finished_post_audit_pending`, three completed exit0 cases, completed summaries, and six complete31-sample/31-download phases. Existing performance budget failures are retained and are not a reason to skip input auditing. No test/model/performance call occurs.

After root release, invoke `python3 -B .local/monthly-report-v3/performance-final09-post-audit-preparation/run.py --root-release <release.json>`. It writes only a new `result.json` in this preparation directory; an existing result is never overwritten. Its `audit_pass` is computed only from observed checks. Exceptions retain an incomplete/failed result and nonzero exit. No fallback, sample repair or silent retry.

Full raw/KB reads and all output comparisons occur strictly after formal measurements. They will warm OS caches and can take substantial time (original KB plus six retained copies). They are outside every DOM-click latency sample. Physical Safari, formally measured p95/budgets, model semantics and scientific validity remain separate conclusions.
