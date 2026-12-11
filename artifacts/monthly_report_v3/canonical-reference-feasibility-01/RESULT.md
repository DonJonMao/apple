# Canonical reference experiment01: measured and rejected

This is a single-graph synthetic serialization microbenchmark, not product or browser latency. All52 conformance cases passed and all four kernels matched exact baseline bytes and hashes. Product/source snapshot and model ledger stayed unchanged.

| Kernel | Original seconds | str total seconds | bytes total seconds |
| --- | ---: | ---: | ---: |
| multi_fact_hash | 1.549937 | 9.453091 | 6.961782 |
| sleep_strength_fact_hash | 0.578049 | 1.643991 | 1.079880 |
| sleep_strength_current_fact_hash | 0.386058 | 0.493614 | 0.341774 |
| raw_child_multi_members_canonical_encoding | 1.480175 | 2.960081 | 2.255982 |

Candidate totals include fresh-owner complete type proof, reference encoding, controlled shallow copies, collision/count checks, replacement, UTF-8 output, hashing and owner exit. One iteration per variant; baseline encoded bytes remain resident during the candidate, and equality checks are outside the encoder kernel timer.

Do not integrate this implementation: whole-multi/member paths became slower. For whole-multi str, replacement alone took5.467s and final token checks1.768s; bytes replacement3.360s and final checks1.568s. The21-reference current-sleep bytes case was about0.044s lower in this observation, without a stability claim. A single-pass alternative is only a future candidate, not executed here.

No database, report, model, network, product builder or public copy-contract test was invoked. Fixed input is the already trusted private child graph from process-feasibility-01, not the final generated report; parent-added fields and all formal DOM work are excluded. Full formal09 target cold27.349s remains failed. Preserve preparation, scripts, conformance evidence and the failed performance approach without rewriting earlier results.
