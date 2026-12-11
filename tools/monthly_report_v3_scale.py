"""Create a separate declared-target load simulation from the old synthetic input."""
from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from tests.monthly_report_v3_fixture import augment_personal_with_monthly_v3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("Use an unused synthetic database path")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(args.source.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        assert source.execute("SELECT file_sha256 FROM import_batch").fetchall() == [("synthetic-personal-two-years-27112026",)]
        with closing(sqlite3.connect(args.output)) as destination:
            source.backup(destination)
    with closing(Repository(args.output)) as repo:
        result = augment_personal_with_monthly_v3(repo)
    result["original_source_read_only"] = str(args.source.resolve())
    result["scope"] = "separate_v3_declared_target_load_simulation_not_original_personal_benchmark"
    args.output.with_suffix(".json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["scale_simulation"], ensure_ascii=False))


if __name__ == "__main__":
    main()
