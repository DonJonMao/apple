# Canonical reference fragment feasibility 01 — prepare only

This is a pure local serialization/hash microbenchmark candidate. No source/tests/tools changes, no report generation, database access, HTTP, model or product-child execution. Do not run the benchmark, its conformance cases, or load the 17 MB child payload during formal browser09. Root must release one later run explicitly. Existing process experiment, optimization review and native type probe remain unchanged.

## Real source schema and exact encoders

The only controlled paths are each top-level `sleep_strength` / `sleep_strength_current` metric's `value.groups[].rows[].reference`, `value.groups[].support[].reference`, and `value.groups[].counterexamples[].reference`. In actual sleep_strength.py, support/counterexamples contain the SAME row objects selected from rows. Every serialized placement counts, including shallow-copy memo hits. Comparable training sessions, buckets, adjacent changes, raw sleep records and arbitrary other `reference` keys are not rewritten.

Reference dictionaries remain original values. Only root/metric/value/group headers, these three row-list paths and the corresponding row headers are shallow copied. No full-graph clone or Python reimplementation of JSON encoding is used. Same-value/different-identity references remain distinct entries; strong references prevent id reuse. A private, single-threaded readonly owner controls cache lifetime and cannot be reused after exit. This does not claim detection of arbitrary mutation during an active owner, nor change any public builder or mutable-result isolation contract. A new owner is required after input mutation.

Fact hashing matches `science.contracts.canonical_hash`: json.dumps(sort_keys=True, ensure_ascii=False, default=str, allow_nan=False), standard whitespace, then UTF-8 SHA256. Sleep metric fact hash inputs are `[value.version, metric.window, metric.cutoff_time, value]`, NOT metric.algorithm_version. Whole multi fact hash excludes calendar_facts, existing fact_id, and the attribution/history fields appended after its original hash. Its baseline must match the child's frozen fact_id. Member encoding uses the existing stdlib compact separators, no default, allow_nan=True. Actual byte equality as well as hashes is required, not only decoded-value equality.

## Shortcut and deterministic collision protection

The owner first obtains an exact builtin/string-key/acyclic graph proof, without invoking extension hooks. This full proof is timed and reported separately AND included in the fresh-owner total. Extensions, mixed keys, cycles, strict nonfinite input or unsupported schema route directly to the original encoder, without first invoking default twice. Native/orjson output is never used.

Each selected reference is encoded once per identity and complete encoder profile. The readonly owner keeps those original canonical bytes. A private sentinel replaces only a shallow-copy reference slot; stdlib's private default recognizes only this owner's exact sentinels and emits deterministic ASCII marker strings. It does not normalize numbers or replace user data by equality.

For every active token, actual sentinel-default calls and the token's count in the template must equal the expected serialized placements. Every encoded reference fragment must be free of EVERY active token, preventing later replace calls from rewriting earlier inserted fragments. Token identities are deterministic, never probabilistic. Raw input strings/keys or nested reference content that collide cause complete original-encoder fallback. No retry selecting a random marker is allowed. The implementation may also check no active token remains after replacement; that extra verification cost must be timed rather than hidden.

Two variants can be compared: C str.replace with a single final UTF-8 encoding, and C bytes.replace. Both reuse the same stdlib reference bytes/config and must exactly equal original bytes. Token counting, fragment cross-checks, default callbacks, shallow copies, scans, replacement allocations, hashing and fallback are timed. Repeated full scans/copies for tens of tokens can create GB of memory traffic and may erase any gain. Nothing here claims a speedup before the released run.

## Fixed trusted input and future run

Read only the already completed process-feasibility-01 private child pickle: exactly 17,296,206 bytes, SHA256 `9bddb3f5a74dc0889650f70ba7e4a76ff644307bea06584f9567f1722aea54f3`. Bind the original child-receipt bytes/SHA too. Paths are fixed, not user-provided. Check length/SHA before a restricted builtin unpickler that rejects globals/persistent references, reject trailing bytes, then require exact builtin facts. No arbitrary external pickle or network interface exists.

The future single invocation first runs pure synthetic conformance cases, then loads the fixed graph and measures: (1) whole multi fact hash, (2) both sleep metric fact hashes, (3) top-level member canonical encoding. A member batch excludes calendar/history/attribution entries consumed separately by parent assembly; it is the raw child graph workload, not a generated final report (which later gains observation_summary etc.). Record that limitation.

For each kernel, measure the baseline and both candidate variants with fresh owners; include owner proof/registration/reference preencoding costs in candidate totals. Optional reuse-within-owner results must be separately labelled, never passed off as fresh costs. Each timed operation runs once by default, no P95/15-second/product-latency inference. Raw data and encoded report contents are not printed or exported, only lengths, hashes, counters, outcomes and phase times. Preserve failures and immutable previous runs; use a new result directory instead of overwriting.

Required synthetic boundaries include NaN/Inf with both policies, arbitrary Python bigints, signed zero, Unicode/escaping/surrogates, marker string/key collisions, cross-fragment token collisions, equal values with distinct identities, shared row placements, custom/default side-effect counts, mixed keys/cycles, no input mutation, new-owner visibility of updates and closed-owner rejection.

Only preparation/AST/static review is currently authorized. A future root release is required before any conformance or microbenchmark execution.
