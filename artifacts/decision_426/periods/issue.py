"""From a checkout root, issue synthetic reports to a fresh private directory outside Git."""

import argparse
import hashlib
import os
import time
from contextlib import chdir, closing
from pathlib import Path

from artifacts.decision_425.periods import build as f
from tests.report_fixture_421 import MID


def scenarios():
    base = f.cases()
    for name in ("incline", "dense", "two", "again", "order", "split", "effort", "moved"):
        for prior in (False, True):
            yield name + ("_prior" if prior else ""), base[name], MID if prior else None
    for name, values in (
        ("peak", [12, 9, 12, 11, 10, 9]),
        ("valley", [12, 9, 7, 6, 8, 9]),
        ("pause", [14, 9, 11, 11]),
        ("rebound", [11, 9, 15, 8, 10]),
    ):
        yield (
            name,
            [
                dict(day=d, hour=18, entries=[(f.I, [v]), (f.F, [12])][:: -1 if i else 1])
                for i, (d, v) in enumerate(zip((2, 7, 13, 18, 21, 25), values))
            ],
            None,
        )
    for name, reps in (
        ("both_up", [[7], [8, 6], [9, 7]]),
        ("both_down", [[10], [9, 7], [8, 6]]),
        ("opposite", [[7], [8, 7], [9, 6]]),
        ("unequal", [[9, 11], [10, 6], [11, 7]]),
    ):
        yield (
            name,
            [
                dict(day=d, hour=17, entries=[(f.B, r)])
                for d, r in zip((23, 25, 28), reps, strict=True)
            ],
            f.WEEK_CUTOFF,
        )


def make(folder, case, rows, prior):
    work = folder / case
    work.mkdir(parents=True)
    db = work / ".local/healthzip.sqlite3"
    with chdir(work), closing(f.Repository(db)) as repo:
        ids = f.make(repo, rows)
        source = f.independently(db)
        assert set(source) == set(ids)
        f.save(work / "raw.json", source)
        f.save(work / "input.json", dict(rows=rows, prior=prior))
        for kind, cutoff in (("week", prior), ("month", f.MONTH_CUTOFF)):
            if not cutoff:
                continue
            start = time.perf_counter()
            doc, summary = f.issue(repo, cutoff)
            elapsed = time.perf_counter() - start
            graph = summary["graph"]
            for ref, mark in graph["marks"].items():
                assert (mark["revision"], mark["value"]) == (
                    source[ref]["revision"],
                    source[ref]["reps"],
                )
            markdown = doc["markdown"].encode()
            (work / (kind + ".md")).write_bytes(markdown)
            data = dict(
                report=doc["report_id"],
                version=doc["version"],
                seconds=elapsed,
                sha256=hashlib.sha256(markdown).hexdigest(),
                brief=summary["brief"],
                fields=[
                    {k: s[k] for k in ("titles", "order", "highlight", "guide") if k in s}
                    for s in graph["scopes"]
                ],
                actions=summary["brief_links"]["action"],
            )
            assert f.load_report(repo, data["report"])["markdown"].encode() == markdown
            f.save(work / (kind + ".json"), data)
        assert source == f.independently(db)
        print(case, data["fields"][0]["titles"]["month"][:60], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for i, sample in enumerate(scenarios()):
        if i % int(os.getenv("WORKERS", "1")) == int(os.getenv("WORKER", "0")):
            make(args.output.resolve(), *sample)
