"""Run two consecutive Chromium full report matrices and neighboring paths."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

ENTRIES = (
    ("original-five", "phase4_audit_browser.py"),
    ("previous-four", "phase4_reaudit_browser.py"),
    ("follow-up", "phase5_report_browser.py"),
)
NEIGHBORS = (
    ("period-reading", "phase4_report_browser.py"),
    ("async", "phase5_async_browser.py"),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    script_dir = Path(__file__).resolve().parent
    source = subprocess.run(["git", "rev-parse", "HEAD"], cwd=script_dir,
                            capture_output=True, text=True, check=False)
    revision = source.stdout.strip() or None
    runs = []
    started = datetime.now(timezone.utc).isoformat()

    def execute(folder, suite, filename):
        result = output / folder / suite
        begin = monotonic()
        run = subprocess.run([sys.executable, str(script_dir / filename), "--output", str(result)], check=False)
        record = {"suite": suite, "attempt": folder, "seconds": round(monotonic() - begin, 3), "exit": run.returncode}
        receipt = result / "browser-results.json"
        if receipt.is_file():
            observed = json.loads(receipt.read_text(encoding="utf-8"))
            widths = sorted(observed["results"])
            assert widths == ["1440", "390"], (suite, widths)
            record.update(browser=observed["browser"], widths=widths, evidence=str(receipt.relative_to(output)))
        runs.append(record)
        (output / "browser-matrix.json").write_text(json.dumps({
            "revision": revision, "started_at": started, "runs": runs,
            "complete": len(runs) == 8 and all(item["exit"] == 0 for item in runs),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if run.returncode:
            raise SystemExit(run.returncode)

    for attempt in (1, 2):
        for suite, filename in ENTRIES:
            execute(f"round-{attempt}", suite, filename)
    for suite, filename in NEIGHBORS:
        execute("adjacent", suite, filename)


if __name__ == "__main__":
    main()
