"""Replay the controlled sleep inputs in separate disposable databases."""
import argparse
import gzip
import json
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from tests.integration.test_pretraining_sleep_420 import CASES, _card, _sleep, signed_reading

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
output = parser.parse_args().output.resolve()
output.mkdir(parents=True)
summary = {}
for case, settings in CASES.items():
    with TemporaryDirectory() as directory, chdir(directory), closing(Repository(Path(directory) / "test.db")) as repo:
        review = signed_reading(repo, **settings)
        data = json.dumps(review, ensure_ascii=False, indent=2).encode()
        (output / f"{case}.json.gz").write_bytes(gzip.compress(data))
        summary[case] = {"inputs": settings, "id": review["review_id"], "baseline": _sleep(review),
                         "first_card": review["today_reading"]["body"], "details": _card(review)}
        print(case, summary[case]["first_card"], flush=True)
(output / "receipt.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
