# Storage candidate 04, authorized proposal before implementation

Recorded 2026-12-11. Baseline e9d7bbe6ac781f163ff5e55692e902f263e9f7a5 is already pushed. Preserve worker02, profile03 and all earlier evidence unchanged. This document is a software proposal, not a latency result.

## Evidence

Worker02 cold request: 31.444776386 seconds; not a formal browser sample. Its save-to-return interval is approximately 10.642 seconds. Profile03: 47.068 seconds INCLUDING cProfile overhead; save_content 15.5016, JsonInspection 7.1203 (_scan_members 6.5517, own 5.2173), _save_multi_period 6.8478, encoded_members 1.6208, subsequent _save 5.2179 seconds. These two clocks cannot be equated.

Read-only frozen member inspection: sleep_strength 24,881,638 canonical bytes; sleep_strength_current 16,728,181 bytes. Their value.groups arrays contain 43 and 11 items. Several complete groups are approximately 5.1 MB. The current implementation repeatedly encodes value/groups and unsuccessful half-list chunks, including successive roughly 10.2 MB suffixes.

## Authorized design

1. Remove minimum_hint and all per-string/key/container size arithmetic. Keep numeric compatibility, string-key/plain JSON proofs, and temporary container seen identities only. Preserve public numeric gate and saved decoder flags.
2. Preserve exact legacy single encoding for ordinary small reports. A bounded shape lookahead may select actual member encodings first, but is not a fit/skip proof. Only actual compact bytes can prove that legacy cannot fit; compact fit still requires real legacy whitespace bytes.
3. For exact ordinary string-key JSON members, first reuse their actual top-level encoding. Fit members remain one part regardless of width.
4. For an actually oversized member, use transient child-buffer plans. Wide parent nodes are not JSON-encoded again. Plans track exact punctuation/key/value byte lengths. If a parent fits, assemble its canonical buffer and save it once, without retaining temporary child database rows. If it exceeds the budget, save children and use the existing FORMAT1 index nodes.
5. Oversized arrays use each item's actual encoded bytes and greedy byte-bounded array blocks instead of retrying half arrays. An oversized item keeps the existing item wrapper so every list-index child restores to a list.
6. Keep mixed keys, custom containers, normalization/collisions, stdlib NaN/Infinity/negative-zero/large integer semantics, cycles, errors, row limits, old readers, lazy reads and audit reconstruction. Do not restore an all-container features table. Release buffers on every outcome.

## Honest bounds and acceptance

Only wide parents handled by a plan avoid repeated JSON encoding; narrow frontier units are encoded once, and fit parents merely join bytes. Unknown narrow subtrees that themselves fail may still repeat coverage at deeper levels, so there is no arbitrary-JSON single-encoding claim. Pending buffers must be flushed only after actual length proves the parent oversized, with bounded pending prefixes; original top-level member caches are separate memory. No claim of O(8 MiB) total memory.

Meaningful regressions: exact small legacy bytes without unnecessary member preparation; top-level and nested 1200-wide fit values stored as single parts without orphan temporary rows; approximately 5.1 MB items remain whole; monkeypatched encoder rejects repeated known-wide parent encodings and counts item encodings; every leaf/index meets actual row limits; old/new FORMAT1 readers and offline audit agree; mixed-key/numeric/custom/cycle/rollback/tamper/lazy-read cases remain valid. Run 240 deterministic codec comparisons against e9, adjacent regression, Ruff and diff check. Freeze owned source/test hashes afterwards. No worker/profile/browser/model runs in this task.

Even eliminating all worker02 save time leaves more than 15 seconds. This candidate alone cannot establish the end-to-end target.
