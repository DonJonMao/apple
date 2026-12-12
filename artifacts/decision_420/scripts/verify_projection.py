"""Run with the product installed. Recompute the local reading from frozen synthetic facts."""
from collections import Counter
from pathlib import Path
import gzip
import json

from healthzip.training.session_review_reading import today_reading

root = Path(__file__).resolve().parents[1]
groups = {
    "after/fresh/*.json.gz": 13,
    "after/extras/*.json.gz": 15,
    "flow/after/*/issue.json.gz": 10,
    "navigation/*/issue.json.gz": 23,
    "regression-history/*/review.json.gz": 14,
    "regression-signed/*.json.gz": 48,
    "sleep/after/*.json.gz": 19,
}
counts = Counter()
for pattern, expected in groups.items():
    for path in sorted(root.glob(pattern)):
        if path.name.endswith((".week.json.gz", ".month.json.gz")):
            continue
        with gzip.open(path) as f:
            data = json.load(f)
        facts = data.get("review", data)
        frozen = facts["today_reading"]
        current = today_reading(facts, facts["window_days"])
        assert current == frozen, (path, [key for key in current if current[key] != frozen.get(key)])
        counts[pattern] += 1
    print(pattern, counts[pattern], "matched")
    assert counts[pattern] == expected
print("Identical full readings, including evidence", sum(counts.values()))
