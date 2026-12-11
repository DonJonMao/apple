# Historical-goal private session borrowing

This narrow batch changes training/service.py, analytics/training_performance.py and one new test file. Their frozen SHA-256 values are in receipt.json. The proposal was saved before implementation.

The private session_as_of flag skips the final whole-session copy only for the matching explicit report_event_reads scope, with no active connection transaction. It reconstructs every original cutoff independently. Public/default and outside-scope behavior retain the original return path; transactions/savepoints keep independent copies. No session result cache was introduced.

Only the controlled historical-goal replay and direct fallback borrow. Audited consumers read plan overlays but return freshly validated selection DTOs, option lists and target lists. The external historical_sessions callback interface is unchanged. Calendar output and binding remain unchanged because their projections currently expose mutable plan/condition fragments.

Targeted verification passed15 cases initially, then17 after strengthening nonempty longitudinal assertions and both direct/prefetched goal routes. The complete adjacent regression passed108 tests in15.87 seconds; Ruff and targeted diff check passed. The new tests compare complete nonempty longitudinal objects and canonical hashes against the original forced-copy behavior, and verify public mutation, users/workspaces, exact cutoffs, conflicts, deletion/undo, source revisions, external commits, transactions and savepoint rollback.

No failing test was hidden or disabled. This batch did not run a full suite, worker, profile, browser, benchmark or model. It does not claim an actual speedup or15-second completion. Parent verification is separate.
