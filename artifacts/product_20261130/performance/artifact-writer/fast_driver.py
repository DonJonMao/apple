"""Evidence-only serialization bootstrap; production and benchmark files stay unchanged."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools"))

import followup_report_benchmark as benchmark  # noqa: E402

from healthzip.workflows.period_report import _fast_json_compatible  # noqa: E402

try:
    import orjson
except ImportError:
    orjson = None

VERSION = "benchmark-artifact-writer-lossless-1"
BASE_BENCHMARK = Path(benchmark.__file__).resolve()
BASE_MANIFEST = benchmark.manifest


def encode(value):
    if orjson is not None and _fast_json_compatible(value):
        try:
            options = (orjson.OPT_INDENT_2 | orjson.OPT_PASSTHROUGH_DATETIME
                       | orjson.OPT_PASSTHROUGH_DATACLASS | orjson.OPT_PASSTHROUGH_SUBCLASS)
            return orjson.dumps(value, option=options) + b"\n"
        except TypeError:
            pass
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def write(path, value):
    path.write_bytes(encode(value))


def manifest():
    values = BASE_MANIFEST()
    values[str(Path(__file__).resolve())] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return values


def method():
    return {"version": VERSION, "bootstrap_path": str(Path(__file__).resolve()),
        "bootstrap_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "unchanged_base_benchmark_sha256": hashlib.sha256(BASE_BENCHMARK.read_bytes()).hexdigest(),
        "orjson_version": getattr(orjson, "__version__", None),
        "overrides": ["benchmark artifact write() only", "manifest includes this bootstrap", "controller worker path points to this same bootstrap"],
        "unchanged": ["all production files", "worker/controller operation order", "perf_counter boundaries",
                      "one cold and 30 complete warm samples", "all reading_view values", "original synthetic fixture"],
        "compatibility": "_fast_json_compatible eligibility plus stdlib fallback; no artifact fields trimmed",
        "timing_scope": "serialization occurs after measured calls; small cold-stage progress writes remain inside existing progress timing"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", type=Path)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--knowledge-root", type=Path)
    parser.add_argument("--shared-knowledge-root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cutoff", default="2026-11-22T00:00:00+08:00")
    parser.add_argument("--period", choices=("week", "month"), default="week")
    parser.add_argument("--warm", type=int, default=30)
    parser.add_argument("--concurrent-load", required=True)
    parser.add_argument("--worker-phase", choices=("generation", "read", "audit"))
    args = parser.parse_args()
    if not (args.knowledge_root or args.shared_knowledge_root):
        parser.error("provide knowledge root")
    destination = (args.output / ("writer-method-" + args.worker_phase + ".json")
                   if args.worker_phase else args.output.parent / (args.output.name + "-writer-method.json"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    write(destination, method())
    benchmark.write = write
    benchmark.manifest = manifest
    benchmark.__file__ = str(Path(__file__).resolve())
    benchmark.worker(args) if args.worker_phase else benchmark.controller(args)


if __name__ == "__main__":
    main()
